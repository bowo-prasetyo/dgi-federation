"""A simulated network of validators, in process (ADR 0007 §10.8 item 6).

It is not a consensus protocol; it exercises the application's side of forced
inclusion. Each validator runs its own :class:`dgi.orderer.Application`, with its
own mempool and Ed25519 key. For each height, rounds run in turn: the round's
proposer (in rotation, by height and round) makes a proposal, every validator
runs ``ProcessProposal``, and the proposal is committed only if validators with
more than two thirds of the voting power accept it **and** precommit for it with
a valid extension. Each validator that accepts it precommits with a vote extension
(``ExtendVote``); a precommit whose extension fails ``VerifyVoteExtension`` is
rejected by the validators that receive it, as CometBFT rejects it, and counts for
nothing. If the valid precommits carry two thirds of the power or less, the round
makes no block and the next round starts. Otherwise every running validator writes
the decided block **together with its extended commit** (the valid votes of the
commit round) to its engine store, as CometBFT saves a block with its extended
commit (§10.6.7 item 1), then runs ``FinalizeBlock`` and ``Commit``. The next
proposer puts the extended commit in ``inclusionReports``.

**Restarts.** With a ``directory``, each validator keeps its two stores on disk,
and :meth:`SimulatedNetwork.restart` discards the validator and builds a new one
from its directory alone: the application replays its committed blocks, a decided
block it had not committed is replayed from the engine store (as
:class:`dgi.orderer.SingleValidatorOrderer` does), and the extended commit is read
back from the engine store. The mempool is not kept. A ``fault`` hook can stop a
validator at a named point of committing a block (``decided``, ``finalized``); it
is then down until restarted.

There is no mempool gossip unless a test calls :meth:`SimulatedNetwork.gossip`.

Byzantine behaviour is given per validator, as hooks: ``propose`` changes the
operations of its proposals, and ``extend`` changes its extensions.

The commit round of the last height comes from the network, as it comes from
CometBFT, not from the proposer (§10.6.6 item 2).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .consensus import (
    ConsensusParams,
    Genesis,
    Validator,
    make_vote,
    private_key,
    public_bytes,
)
from .orderer import (
    MAX_MEMPOOL_BYTES,
    MAX_MEMPOOL_TXS,
    Application,
    Block,
    BlockStore,
    Mempool,
    RecoveryError,
    recheck,
    submit_to,
)
from .registry import Result

Propose = Callable[["SimValidator", int, int, list[str]], list[str]]
Extend = Callable[["SimValidator", str, bytes], bytes]


class Crash(Exception):
    """A validator's process stops here (raised by a ``fault`` hook)."""


@dataclass
class Round:
    """What happened in one round: who proposed, whether the proposal was accepted, the power of
    the precommits with a valid extension, and whether the block was committed."""

    height: int
    round: int
    proposer: int
    proposed: bool
    accepted_power: int = 0
    valid_power: int = 0
    committed: bool = False


class SimValidator:
    """One validator: its key, its application, its mempool, and its two stores, the engine's
    (decided blocks with their extended commits) and the application's (committed blocks)."""

    def __init__(self, index: int, chain_id: str, key_seed: bytes, genesis: Genesis, *,
                 max_mempool_txs: int, max_mempool_bytes: int, directory: Path | None = None) -> None:
        self.index, self.chain_id, self.genesis, self.directory = index, chain_id, genesis, directory
        self.key = private_key(key_seed)
        self.validator = next(v for v in genesis.validators if v.public_key == public_bytes(self.key))
        self.engine = BlockStore(None if directory is None else directory / "engine.sqlite", chain_id, "engine")
        self.store = BlockStore(None if directory is None else directory / "application.sqlite", chain_id,
                                "application")
        self.pool = Mempool(max_mempool_txs, max_mempool_bytes)
        self.propose: Propose | None = None
        self.extend: Extend | None = None
        self.down = False
        self.app = Application(chain_id, self.store, None, genesis=genesis)
        self.app.init_chain(chain_id)
        self._handshake()

    def _handshake(self) -> None:
        """Start from what is on disk (§10.4): the committed blocks, then a decided block not yet
        committed, which must extend them."""
        self.app.load()
        app_height, engine_height = self.app.info()[0], self.engine.last_height()
        if engine_height == app_height + 1:
            block = Block.from_dict(self.engine.get(engine_height))
            mismatch = self.app.parent_mismatch(block)
            if mismatch is not None:
                raise RecoveryError(f"the engine's block does not extend the application's chain: {mismatch}")
            self.app.finalize_block(block)
            self.app.commit()
        elif engine_height != app_height:
            raise RecoveryError(f"the application is at height {app_height}, the engine at {engine_height}")
        if app_height and engine_height == app_height and \
                Block.from_dict(self.engine.get(engine_height)).hash != self.app.last_block_hash:
            raise RecoveryError(f"the application's block {app_height} is not the engine's")

    @property
    def last_commit(self) -> dict[str, Any] | None:
        """The extended commit of the latest decided height, from the engine store, or None if
        the store does not hold it (§10.6.7 item 2)."""
        height = self.engine.last_height()
        record = self.engine.get(height) if height else None
        return None if record is None else record.get("extended_commit")

    @property
    def address(self) -> str:
        return self.validator.address

    @property
    def power(self) -> int:
        return self.validator.power

    def submit(self, tx: str) -> Result:
        return submit_to(self.app, self.pool, tx)

    def proposal(self, height: int, round_: int, commit_round: int) -> Block | None:
        """Its proposal for ``height``, or None if it cannot make one: a validator without the
        extended commit of the last height does not propose (§10.6.7 item 2)."""
        reports = None
        if self.app.extensions_at(height):
            last = self.last_commit
            if last is None or last["height"] != height - 1:
                return None
            reports = {"height": height - 1, "round": last["round"], "votes": last["votes"]}
        txs = self.app.prepare_proposal(self.pool.txs(), height, reports=reports)
        if self.propose is not None:
            txs = self.propose(self, height, round_, txs)
        _, app_hash = self.app.info()
        return Block(chain_id=self.chain_id, height=height, last_block_hash=self.app.last_block_hash,
                     last_app_hash=app_hash, last_commit_round=commit_round, txs=tuple(txs))

    def extension(self, block: Block) -> bytes:
        ext = self.app.extend_vote(block.hash, self.pool.txs())
        if self.extend is not None:
            ext = self.extend(self, block.hash, ext)
        return ext

    def decide(self, block: Block, extended_commit: dict[str, Any], fault: Callable[[str], None]) -> None:
        """Write the decided block with its extended commit, in one transaction, then run it to
        Commit (CometBFT saves both before FinalizeBlock)."""
        self.engine.append([{**block.to_dict(), "commit_round": extended_commit["round"],
                             "extended_commit": extended_commit}])
        fault("decided")
        self.app.finalize_block(block)
        fault("finalized")
        self.app.commit()
        recheck(self.app, self.pool, block)


def drop_extended_commit(directory: Path) -> None:
    """Remove the stored extended commit of the latest height from a stopped validator's engine
    store, as after a restore by state sync done offline (Amendment 3 item 3)."""
    db = sqlite3.connect(directory / "engine.sqlite")
    with db:
        height, record = db.execute("SELECT height, record FROM blocks ORDER BY height DESC LIMIT 1").fetchone()
        data = json.loads(record)
        data.pop("extended_commit", None)
        db.execute("UPDATE blocks SET record = ? WHERE height = ?", (json.dumps(data, sort_keys=True), height))
    db.close()


@dataclass
class SimulatedNetwork:
    """``n`` validators of equal voting power, unless ``powers`` says otherwise. With a
    ``directory``, each validator's stores are on disk, in ``directory/validator-<i>``."""

    chain_id: str
    n: int = 4
    powers: list[int] | None = None
    params: ConsensusParams = field(default_factory=lambda: ConsensusParams(vote_extensions=True))
    max_rounds: int = 8
    max_mempool_txs: int = MAX_MEMPOOL_TXS
    max_mempool_bytes: int = MAX_MEMPOOL_BYTES
    directory: Path | None = None

    def __post_init__(self) -> None:
        powers = self.powers or [1] * self.n
        self._seeds = [f"{self.chain_id}/validator/{i}".encode() for i in range(self.n)]
        keys = [private_key(seed) for seed in self._seeds]
        self.genesis = Genesis(self.chain_id, tuple(Validator(public_bytes(k), p) for k, p in zip(keys, powers)),
                               self.params)
        self.validators = [self._open(i) for i in range(self.n)]
        self.rounds: list[Round] = []
        # Who proposes each round: rotation by height and round, unless a test fixes it.
        self.proposer_for: Callable[[int, int], int] = lambda height, round_: (height + round_) % self.n
        # Called with (validator index, point) while a validator commits a block; raise Crash to stop it.
        self.fault: Callable[[int, str], None] = lambda index, point: None

    def _open(self, i: int) -> SimValidator:
        return SimValidator(i, self.chain_id, self._seeds[i], self.genesis, max_mempool_txs=self.max_mempool_txs,
                            max_mempool_bytes=self.max_mempool_bytes,
                            directory=None if self.directory is None else self.directory / f"validator-{i}")

    def restart(self, i: int) -> SimValidator:
        """Discard validator ``i`` and start a new one from its directory alone. Its hooks and
        mempool are gone with the old one."""
        if self.directory is None:
            raise RuntimeError("a restart from disk needs the network's directory")
        self.validators[i] = self._open(i)
        return self.validators[i]

    @property
    def running(self) -> list[SimValidator]:
        return [v for v in self.validators if not v.down]

    @property
    def height(self) -> int:
        return max(v.app.info()[0] for v in self.running)

    @property
    def commit_round(self) -> int:
        """The round in which the last height was committed, as CometBFT gives it: from the
        decided block's commit, which every running validator stored."""
        last = max(self.running, key=lambda v: v.engine.last_height())
        height = last.engine.last_height()
        return last.engine.get(height)["commit_round"] if height else 0

    @property
    def total_power(self) -> int:
        return self.genesis.total_power

    def submit(self, tx: str, to: list[int] | None = None) -> list[Result]:
        """A client sends an operation to every validator (§10.6.3 item 8), or to those named."""
        return [self.validators[i].submit(tx) for i in (range(self.n) if to is None else to)
                if not self.validators[i].down]

    def gossip(self) -> None:
        """Mempool gossip, best effort in CometBFT: each validator passes on what it holds. The
        simulation runs it only when a test calls it, so that tests decide who holds what. A
        forced operation was reported by an honest validator, and gossip is how its contents reach
        a proposer that lacks them (§11.6 item 3)."""
        held = [tx for v in self.running for tx in v.pool.txs()]
        for v in self.running:
            for tx in held:
                if tx not in v.pool:
                    v.submit(tx)

    def step(self) -> Block:
        """Run rounds until a block is committed at the next height."""
        height = self.height + 1
        for round_ in range(self.max_rounds):
            index = self.proposer_for(height, round_)
            proposer = self.validators[index]
            block = None if proposer.down else proposer.proposal(height, round_, self.commit_round)
            record = Round(height, round_, index, proposed=block is not None)
            self.rounds.append(record)
            if block is None:
                continue
            accepting = [v for v in self.running if v.app.process_proposal(block)]
            record.accepted_power = sum(v.power for v in accepting)
            if 3 * record.accepted_power <= 2 * self.total_power:
                continue
            votes, record.valid_power = self._precommits(block, round_, accepting)
            if 3 * record.valid_power <= 2 * self.total_power:
                continue  # too few valid precommits: the round times out
            record.committed = True
            self._commit(block, round_, votes)
            return block
        raise RuntimeError(f"no block committed at height {height} in {self.max_rounds} rounds")

    def run(self, blocks: int) -> list[Block]:
        return [self.step() for _ in range(blocks)]

    def _precommits(self, block: Block, round_: int, voters: list[SimValidator]) -> tuple[list[dict[str, str]], int]:
        """Each accepting validator precommits with its extension. The others run
        ``VerifyVoteExtension`` and reject a precommit that fails it: it counts for nothing, and
        is not in the extended commit."""
        votes, power = [], 0
        for v in voters:
            ext = v.extension(block)
            if all(other.app.verify_vote_extension(ext, block.hash) for other in self.running if other is not v):
                votes.append(make_vote(v.key, ext, block.height, round_, self.chain_id))
                power += v.power
        return votes, power

    def _commit(self, block: Block, round_: int, votes: list[dict[str, str]]) -> None:
        extended_commit = {"height": block.height, "round": round_, "votes": votes}
        for v in self.running:
            try:
                v.decide(block, extended_commit, lambda point, i=v.index: self.fault(i, point))
            except Crash:
                v.down = True

    def results(self, block: Block) -> list[list[int]]:
        """The result codes of ``block`` on each running validator, from its committed store."""
        return [[code for code, _ in v.store.get(block.height)["results"]] for v in self.running]


__all__ = ["Crash", "Round", "SimValidator", "SimulatedNetwork", "drop_extended_commit"]
