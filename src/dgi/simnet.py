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

**Recovery** (Amendment 5, §16). If no validator holds the extended commit of the last
height H, no validator can propose and the chain stops. :meth:`SimulatedNetwork.recover`
then runs the recovery procedure: validators with more than two thirds of the power must
have committed the same block H with the same app hash, or the chain stays stopped; each
running validator signs a recovery vote for the restart configuration (the genesis with
its :class:`dgi.consensus.Recovery`), at most one per recovery number, with a fresh
extension over its mempool; the certificate, with more than two thirds of the power, is
written to every validator's directory with the configuration's hash, and every validator
restarts under it. The first block after the restart must start with the certificate.

There is no mempool gossip unless a test calls :meth:`SimulatedNetwork.gossip`.

Byzantine behaviour is given per validator, as hooks: ``propose`` changes the
operations of its proposals, ``extend`` changes its extensions, and ``recover`` the
extension of its recovery vote.

The commit round of the last height comes from the network, as it comes from
CometBFT, not from the proposer (§10.6.6 item 2).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .beacon import DrandChain
from .consensus import (
    ConsensusParams,
    Genesis,
    Recovery,
    ReportsError,
    Validator,
    ValidatorSet,
    certificate,
    genesis_hash,
    make_recovery_vote,
    make_vote,
    private_key,
    public_bytes,
    verify_certificate,
    verify_extended_commit,
)
from .keys import KeyPair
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
from .snapshot import encode_metadata

Propose = Callable[["SimValidator", int, int, list[str]], list[str]]
Extend = Callable[["SimValidator", str, bytes], bytes]
Recover = Callable[["SimValidator", bytes], bytes]

PACKAGE = "recovery.json"  # the recovery package a validator restarts under
SIGNED = "recovery-votes.json"  # the recovery votes a validator has signed, by number


class Crash(Exception):
    """A validator's process stops here (raised by a ``fault`` hook)."""


class RecoveryRefused(Exception):
    """A validator will not sign this recovery vote (§16.2 items 1 and 4)."""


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
        self.engine = BlockStore(None if directory is None else directory / "engine.sqlite", chain_id, "engine", genesis.start)
        self.store = BlockStore(None if directory is None else directory / "application.sqlite", chain_id,
                                "application", genesis.start)
        self.pool = Mempool(max_mempool_txs, max_mempool_bytes)
        self.propose: Propose | None = None
        self.extend: Extend | None = None
        self.recover: Recover | None = None
        self.down = False
        self.app = Application(chain_id, self.store, None, genesis=genesis)
        self.app.init_chain(chain_id)
        self._handshake()
        self.certificate = self._load_certificate()

    def _load_certificate(self) -> dict[str, Any] | None:
        """The certificate of the recovery this validator restarts under, from its package. A
        package for another configuration is refused: the operator installed the wrong one."""
        if self.genesis.recovery is None:
            return None
        if self.directory is None or not (self.directory / PACKAGE).exists():
            return None
        package = json.loads((self.directory / PACKAGE).read_text())
        if package["config_hash"] != genesis_hash(self.genesis):
            raise RecoveryError("the recovery package is for another restart configuration")
        return package["certificate"]

    def _handshake(self) -> None:
        """Start from what is on disk (§10.4): the committed blocks, then a decided block not yet
        committed, which must extend them."""
        self.app.load()
        if self.app.stateless:
            return  # it waits for a snapshot of the branch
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
        if app_height > self.genesis.start and engine_height == app_height and \
                Block.from_dict(self.engine.get(engine_height)).hash != self.app.last_block_hash:
            raise RecoveryError(f"the application's block {app_height} is not the engine's")

    @property
    def last_commit(self) -> dict[str, Any] | None:
        """The extended commit of the latest decided height, from the engine store, or None if
        the store does not hold it (§10.6.7 item 2)."""
        height = self.engine.last_height()
        record = self.engine.get(height) if height > self.genesis.start else None
        return None if record is None else record.get("extended_commit")

    def extended_commit_of(self, height: int) -> dict[str, Any] | None:
        """The extended commit of block ``height`` it holds, if that is its latest decided height
        and the commit passes :func:`verify_extended_commit` for the block it stored; else None.
        A stored commit that does not verify is as good as lost."""
        commit = self.last_commit
        if commit is None or self.engine.last_height() != height:
            return None
        try:
            verify_extended_commit(self.genesis, commit, height=height,
                                   block_hash=Block.from_dict(self.engine.get(height)).hash)
        except ReportsError:
            return None
        return commit

    @property
    def address(self) -> str:
        return self.validator.address

    @property
    def power(self) -> int:
        return self.validator.power

    def submit(self, tx: str) -> Result:
        return submit_to(self.app, self.pool, tx)

    def proposal(self, height: int, round_: int, commit_round: int, time_ms: int | None = None) -> Block | None:
        """Its proposal for ``height``, or None if it cannot make one: a validator without the
        extended commit of the last height does not propose (§10.6.7 item 2)."""
        reports = None
        rec = self.genesis.recovery
        if rec is not None and height == rec.height + 1:
            if self.certificate is None:
                return None
            reports = self.certificate
        elif self.app.extensions_at(height):
            last = self.last_commit
            if last is None or last["height"] != height - 1:
                return None
            reports = {"height": height - 1, "round": last["round"], "votes": last["votes"]}
        txs = self.app.prepare_proposal(self.pool.txs(), height, reports=reports)
        if self.propose is not None:
            txs = self.propose(self, height, round_, txs)
        _, app_hash = self.app.info()
        return Block(chain_id=self.chain_id, height=height, last_block_hash=self.app.last_block_hash,
                     last_app_hash=app_hash, last_commit_round=commit_round, txs=tuple(txs), time_ms=time_ms)

    def extension(self, block: Block) -> bytes:
        ext = self.app.extend_vote(block.hash, self.pool.txs())
        if self.extend is not None:
            ext = self.extend(self, block.hash, ext)
        return ext

    def recovery_vote(self, restart: Genesis) -> dict[str, str]:
        """Its recovery vote for the restart configuration ``restart`` (§16.2 items 1 and 4).

        It signs only for the block it committed last, with that app hash: never for a height
        below a block it has applied, nor for another block at H. It signs at most one vote per
        recovery number, kept on disk: asked again for the same configuration it returns the
        same vote; asked for another, it refuses. It refuses while it holds an extended commit of
        H that verifies (Revision 1): the chain can continue from that. The extension is fresh,
        over its mempool now, made as for a precommit on block H."""
        rec = restart.recovery
        if rec is None or self.directory is None:
            raise RecoveryRefused("a recovery vote is for a restart configuration, by a validator with its store")
        signed_path = self.directory / SIGNED
        signed = json.loads(signed_path.read_text()) if signed_path.exists() else {}
        config = genesis_hash(restart)
        previous = signed.get(str(rec.number))
        if previous is not None:
            if previous["config_hash"] != config:
                raise RecoveryRefused(f"validator {self.index} already signed recovery {rec.number} for another "
                                      "configuration")
            return previous["vote"]
        if self.extended_commit_of(rec.height) is not None:
            raise RecoveryRefused(f"validator {self.index} holds the extended commit of height {rec.height}: the "
                                  "chain continues from it, without a recovery (§10.6.7 item 3)")
        height, app_hash = self.app.info()
        if (rec.height, rec.block_hash, rec.app_hash) != (height, self.app.last_block_hash, app_hash):
            raise RecoveryRefused(f"validator {self.index} committed block {self.app.last_block_hash} at height "
                                  f"{height}, app hash {app_hash}: not the restart's")
        ext = self.app.extend_vote(self.app.last_block_hash, self.pool.txs())
        if self.recover is not None:
            ext = self.recover(self, ext)
        vote = make_recovery_vote(self.key, restart, ext)
        signed[str(rec.number)] = {"config_hash": config, "vote": vote}
        signed_path.write_text(json.dumps(signed, sort_keys=True))
        return vote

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
    # Name an operator for each validator, so the set is in the state and changes by operations
    # (Amendment 17): validator i is operator ``validator-operator-<i>``'s.
    operators: bool = False
    # A drand network (ADR 0009): its beacon, and the network's true time, in milliseconds, at the
    # first block; it moves on by ``step_ms`` with each block. A validator's clock is the true time
    # plus its entry in ``clock_offset_ms`` (a test sets faulty clocks); a block's time is the
    # power-weighted median of the clocks of the precommits that committed the block before it,
    # as CometBFT's BFT time is (ADR 0009 §3 item 2).
    beacon: DrandChain | None = None
    start_ms: int = 0
    step_ms: int = 1000
    # A genesis made elsewhere, such as a branch's (ADR 0017), with the seeds of its validators' keys, in its order. Its
    # operators' keys are the caller's.
    given: Genesis | None = None
    seeds: list[bytes] | None = None

    def __post_init__(self) -> None:
        powers = self.powers or [1] * self.n
        self._seeds = self.seeds or [f"{self.chain_id}/validator/{i}".encode() for i in range(self.n)]
        keys = [private_key(seed) for seed in self._seeds]
        named = tuple((public_bytes(k).hex(), self.validator_operator(i), self.operator_key(i).public)
                      for i, k in enumerate(keys)) if self.operators else ()
        self.genesis = Genesis(self.chain_id, tuple(Validator(public_bytes(k), p) for k, p in zip(keys, powers)),
                               self.params, validator_operators=named, beacon=self.beacon)
        if self.given is not None:
            self.genesis, self.params, self.n = self.given, self.given.params, len(self.given.validators)
            self.beacon = self.given.beacon
            if [v.public_key for v in self.genesis.validators] != [public_bytes(k) for k in keys]:
                raise ValueError("the seeds aren't those of the genesis's validators")
        self.now_ms = self.start_ms
        self.clock_offset_ms: dict[int, int] = {}
        self._commit_clocks: list[tuple[int, int]] = []  # (power, clock) of the last commit's precommits
        self._last_time_ms = 0
        self.validators = [self._open(i) for i in range(self.n)]
        self.rounds: list[Round] = []
        # Who proposes each round: rotation by height and round, unless a test fixes it.
        self.proposer_for: Callable[[int, int], int] = lambda height, round_: (height + round_) % self.n
        # Called with (validator index, point) while a validator commits a block; raise Crash to stop it.
        self.fault: Callable[[int, str], None] = lambda index, point: None

    def validator_operator(self, i: int) -> str:
        return f"validator-operator-{i}"

    def operator_key(self, i: int) -> KeyPair:
        return KeyPair.from_seed(hashlib.sha256(f"{self.chain_id}/{self.validator_operator(i)}".encode()).digest())

    def consensus_key(self, i: int) -> KeyPair:
        """Validator ``i``'s consensus key as a registry key pair (approvals, proofs of possession)."""
        return KeyPair(private_key(self._seeds[i]))

    def power_at(self, v: SimValidator, height: int) -> int:
        """Validator ``v``'s power at ``height``, from the state (Amendment 17)."""
        found = self.set_at(height).validator(v.address)
        return 0 if found is None else found.power

    def set_at(self, height: int) -> ValidatorSet:
        return max(self.running, key=lambda v: v.app.info()[0]).app.validator_set(height)

    def _open(self, i: int) -> SimValidator:
        return SimValidator(i, self.chain_id, self._seeds[i], self.genesis, max_mempool_txs=self.max_mempool_txs,
                            max_mempool_bytes=self.max_mempool_bytes,
                            directory=None if self.directory is None else self.directory / f"validator-{i}")

    def recover(self, assemble: Callable[[list[dict[str, str]]], list[dict[str, str]]] | None = None, *,
                presented: Iterable[Any] = ()) -> dict[str, Any]:
        """The recovery procedure, once the chain has stopped (§16.2).

        0. No validator can produce the extended commit of H (Revision 1). Every running
           validator is asked for it, and ``presented`` holds commits anyone else brings. If one
           passes :func:`verify_extended_commit` for block H, there is no recovery
           (``RecoveryError``): the chain continues from it. A commit that does not verify is
           ignored.

        1. The stop point: the last committed block and app hash of each running validator.
           Validators with more than two thirds of the power must name the same, or there is no
           recovery and the chain stays stopped (``RecoveryError``).
        2. The restart configuration: the genesis with the next recovery number and that stop
           point.
        3. Each running validator signs its recovery vote, or refuses; ``assemble`` may choose
           which votes go in, as whoever assembles the certificate can.
        4. The certificate must pass :func:`verify_certificate`, with more than two thirds of the
           power; it is written, with the configuration's hash, to every validator's directory,
           and every validator restarts under the configuration.

        Returns the certificate."""
        if self.directory is None:
            raise RuntimeError("a recovery restarts validators from disk: it needs the network's directory")
        power: dict[tuple[int, str, str], int] = {}
        for v in self.running:
            height, app_hash = v.app.info()
            point = (height, v.app.last_block_hash, app_hash)
            power[point] = power.get(point, 0) + v.power
        agreed = [point for point, p in power.items() if 3 * p > 2 * self.total_power]
        if not agreed:
            raise RecoveryError("no stop point is held by validators with more than two thirds of the power: "
                                "the chain stays stopped (ADR 0007 §16.2 item 1)")
        height, block_hash, app_hash = agreed[0]
        holders = [v.index for v in self.running if v.extended_commit_of(height) is not None]
        for commit in presented:
            try:
                verify_extended_commit(self.genesis, commit, height=height, block_hash=block_hash)
            except ReportsError:
                continue
            holders.append(-1)
        if holders:
            who = ", ".join("someone else" if i < 0 else f"validator {i}" for i in holders)
            raise RecoveryError(f"the extended commit of height {height} is held ({who}): the chain continues "
                                "from it, without a recovery (ADR 0007 §16.2 item 7, step 0)")
        number = (self.genesis.recovery.number if self.genesis.recovery else 0) + 1
        restart = replace(self.genesis, recoveries=self.genesis.recoveries + (Recovery(number, height, block_hash,
                                                                                     app_hash),))
        votes = []
        for v in self.running:
            try:
                votes.append(v.recovery_vote(restart))
            except RecoveryRefused:
                continue
        if assemble is not None:
            votes = assemble(votes)
        cert = certificate(restart, votes)
        try:
            verify_certificate(restart, cert)
        except ReportsError as e:
            raise RecoveryError(f"no recovery: {e}") from e
        package = json.dumps({"config_hash": genesis_hash(restart), "certificate": cert}, sort_keys=True)
        self.genesis = restart
        for i in range(self.n):
            (self.directory / f"validator-{i}" / PACKAGE).write_text(package)
            self.restart(i)
        return cert

    def restart(self, i: int) -> SimValidator:
        """Discard validator ``i`` and start a new one from its directory alone. Its hooks and
        mempool are gone with the old one."""
        if self.directory is None:
            raise RuntimeError("a restart from disk needs the network's directory")
        self.validators[i] = self._open(i)
        return self.validators[i]

    def state_sync(self, i: int, source: int) -> SimValidator:
        """Replace validator ``i`` by a node restored from a snapshot of validator ``source``'s
        committed state (Amendment 18, §35.3). Its stores are emptied; its application restores the
        snapshot through ``offer_snapshot`` and ``apply_snapshot_chunk``, checked against the app
        hash ``source`` committed, as a light client would give it; its engine store starts at the
        same height, as CometBFT's does after state sync. It holds no extended commit of that
        height, so it cannot propose the next one."""
        src = self.validators[source].app
        meta, chunks = src.take_snapshot()  # type: ignore[misc]
        height, app_hash = src.info()
        if self.directory is not None:
            shutil.rmtree(self.directory / f"validator-{i}", ignore_errors=True)
        v = self._open(i)
        refused = v.app.offer_snapshot(encode_metadata(meta), height, app_hash, len(chunks))
        if refused is not None:
            raise RecoveryError(f"the snapshot was refused: {refused}")
        for index, chunk in enumerate(chunks):
            status, _, _ = v.app.apply_snapshot_chunk(index, chunk, f"validator-{source}")
            if status != "accept":
                raise RecoveryError(f"chunk {index} was refused")
        v.engine.set_base(encode_metadata(meta), [], app_hash)
        self.validators[i] = v
        return v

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
        return last.engine.get(height)["commit_round"] if height > self.genesis.start else 0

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
        time_ms = self._block_time()
        for round_ in range(self.max_rounds):
            index = self.proposer_for(height, round_)
            proposer = self.validators[index]
            block = None if proposer.down else proposer.proposal(height, round_, self.commit_round, time_ms)
            record = Round(height, round_, index, proposed=block is not None)
            self.rounds.append(record)
            if block is None:
                continue
            total = self.set_at(height).total_power
            accepting = [v for v in self.running if v.app.process_proposal(block)]
            record.accepted_power = sum(self.power_at(v, height) for v in accepting)
            if 3 * record.accepted_power <= 2 * total:
                continue
            votes, record.valid_power = self._precommits(block, round_, accepting)
            if 3 * record.valid_power <= 2 * total:
                continue  # too few valid precommits: the round times out
            record.committed = True
            self._commit(block, round_, votes)
            self._commit_clocks = self._pending_clocks
            if time_ms is not None:
                self._last_time_ms = time_ms
            self.now_ms += self.step_ms
            return block
        raise RuntimeError(f"no block committed at height {height} in {self.max_rounds} rounds")

    def clock_ms(self, i: int) -> int:
        """Validator ``i``'s clock now: the true time plus its offset."""
        return self.now_ms + self.clock_offset_ms.get(i, 0)

    def _block_time(self) -> int | None:
        """The next block's time on a drand network: the power-weighted median of the last commit's
        precommit clocks, as CometBFT's ``weightedMedian``; the true time when there is no such commit
        (the first block, or after a restart). Kept increasing. None on a stand-in network."""
        if self.beacon is None:
            return None
        clocks = sorted(self._commit_clocks, key=lambda pc: pc[1])
        t = self.now_ms
        if clocks:
            half, acc = sum(p for p, _ in clocks) // 2, 0
            for p, c in clocks:
                acc += p
                if acc > half:
                    t = c
                    break
        return max(t, self._last_time_ms + 1)

    def run(self, blocks: int) -> list[Block]:
        return [self.step() for _ in range(blocks)]

    def _precommits(self, block: Block, round_: int, voters: list[SimValidator]) -> tuple[list[dict[str, str]], int]:
        """Each accepting validator precommits with its extension. The others run
        ``VerifyVoteExtension`` and reject a precommit that fails it: it counts for nothing, and
        is not in the extended commit."""
        votes, power = [], 0
        self._pending_clocks: list[tuple[int, int]] = []
        for v in voters:
            if self.power_at(v, block.height) == 0:
                continue  # not in the set at this height: it does not vote (Amendment 17)
            ext = v.extension(block)
            if all(other.app.verify_vote_extension(ext, block.hash) for other in self.running if other is not v):
                votes.append(make_vote(v.key, ext, block.height, round_, self.chain_id))
                power += self.power_at(v, block.height)
                self._pending_clocks.append((self.power_at(v, block.height), self.clock_ms(v.index)))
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


__all__ = ["Crash", "RecoveryRefused", "Round", "SimValidator", "SimulatedNetwork", "drop_extended_commit"]
