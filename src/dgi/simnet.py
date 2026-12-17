"""A simulated network of validators, in process (ADR 0007 §10.8 item 6).

It is not a consensus protocol; it exercises the application's side of forced
inclusion. Each validator runs its own :class:`dgi.orderer.Application`, with its
own mempool and Ed25519 key. For each height, rounds run in turn: the round's
proposer (in rotation, by height and round) makes a proposal, every validator
runs ``ProcessProposal``, and the proposal is committed only if validators with
more than two thirds of the voting power accept it. Then each validator that
accepted it precommits with a vote extension (``ExtendVote``), the extensions are
checked (``VerifyVoteExtension``), and every validator runs ``FinalizeBlock`` and
``Commit``. The votes of the commit round are the **extended commit** of that
height, which every validator keeps, as CometBFT keeps it with the block
(§10.6.7 item 1); the next proposer puts them in ``inclusionReports``.

There is no mempool gossip unless a test calls :meth:`SimulatedNetwork.gossip`.

Byzantine behaviour is given per validator, as hooks: ``propose`` changes the
operations of its proposals, and ``extend`` changes its extensions.

The commit round of the last height comes from the network, as it comes from
CometBFT, not from the proposer (§10.6.6 item 2).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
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
    recheck,
    submit_to,
)
from .registry import Result

Propose = Callable[["SimValidator", int, int, list[str]], list[str]]
Extend = Callable[["SimValidator", str, bytes], bytes]


@dataclass
class Round:
    """What happened in one round: who proposed, and whether its proposal was committed."""

    height: int
    round: int
    proposer: int
    proposed: bool
    accepted_power: int = 0
    committed: bool = False


class SimValidator:
    def __init__(self, index: int, chain_id: str, key_seed: bytes, genesis: Genesis, *,
                 max_mempool_txs: int, max_mempool_bytes: int) -> None:
        self.index, self.chain_id, self.genesis = index, chain_id, genesis
        self.key = private_key(key_seed)
        self.validator = next(v for v in genesis.validators if v.public_key == public_bytes(self.key))
        self.store = BlockStore(None, chain_id, "application")
        self._limits = (max_mempool_txs, max_mempool_bytes)
        self.propose: Propose | None = None
        self.extend: Extend | None = None
        # The extended commit of the latest height: durable, as CometBFT stores it with the block.
        self.last_commit: dict[str, Any] | None = None
        self._boot()

    def _boot(self) -> None:
        self.app = Application(self.chain_id, self.store, None, genesis=self.genesis)
        self.app.init_chain(self.chain_id)
        self.pool = Mempool(*self._limits)

    @property
    def address(self) -> str:
        return self.validator.address

    @property
    def power(self) -> int:
        return self.validator.power

    def restart(self) -> None:
        """Stop and start again: state is rebuilt from the committed blocks; the mempool, which
        CometBFT does not keep, is lost; the extended commit is kept (§10.6.7 item 3)."""
        self._boot()
        self.app.load()

    def submit(self, tx: str) -> Result:
        return submit_to(self.app, self.pool, tx)

    def proposal(self, height: int, round_: int, commit_round: int) -> Block | None:
        """Its proposal for ``height``, or None if it cannot make one: a validator without the
        extended commit of the last height does not propose (§10.6.7 item 2)."""
        reports = None
        if self.app.extensions_at(height):
            if self.last_commit is None or self.last_commit["height"] != height - 1:
                return None
            reports = {"height": height - 1, "round": self.last_commit["round"], "votes": self.last_commit["votes"]}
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


@dataclass
class SimulatedNetwork:
    """``n`` validators of equal voting power, unless ``powers`` says otherwise."""

    chain_id: str
    n: int = 4
    powers: list[int] | None = None
    params: ConsensusParams = field(default_factory=lambda: ConsensusParams(vote_extensions=True))
    max_rounds: int = 8
    max_mempool_txs: int = MAX_MEMPOOL_TXS
    max_mempool_bytes: int = MAX_MEMPOOL_BYTES

    def __post_init__(self) -> None:
        powers = self.powers or [1] * self.n
        seeds = [f"{self.chain_id}/validator/{i}".encode() for i in range(self.n)]
        keys = [private_key(seed) for seed in seeds]
        self.genesis = Genesis(self.chain_id, tuple(Validator(public_bytes(k), p) for k, p in zip(keys, powers)),
                               self.params)
        self.validators = [SimValidator(i, self.chain_id, seed, self.genesis, max_mempool_txs=self.max_mempool_txs,
                                        max_mempool_bytes=self.max_mempool_bytes) for i, seed in enumerate(seeds)]
        self.rounds: list[Round] = []
        self.commit_round = 0  # the round in which the last height was committed
        # Who proposes each round: rotation by height and round, unless a test fixes it.
        self.proposer_for: Callable[[int, int], int] = lambda height, round_: (height + round_) % self.n

    @property
    def height(self) -> int:
        return self.validators[0].app.info()[0]

    @property
    def total_power(self) -> int:
        return self.genesis.total_power

    def submit(self, tx: str, to: list[int] | None = None) -> list[Result]:
        """A client sends an operation to every validator (§10.6.3 item 8), or to those named."""
        return [self.validators[i].submit(tx) for i in (range(self.n) if to is None else to)]

    def gossip(self) -> None:
        """Mempool gossip, best effort in CometBFT: each validator passes on what it holds. The
        simulation runs it only when a test calls it, so that tests decide who holds what. A
        forced operation was reported by an honest validator, and gossip is how its contents reach
        a proposer that lacks them (§11.6 item 3)."""
        held = [tx for v in self.validators for tx in v.pool.txs()]
        for v in self.validators:
            for tx in held:
                if tx not in v.pool:
                    v.submit(tx)

    def step(self) -> Block:
        """Run rounds until a block is committed at the next height."""
        height = self.height + 1
        for round_ in range(self.max_rounds):
            index = self.proposer_for(height, round_)
            block = self.validators[index].proposal(height, round_, self.commit_round)
            record = Round(height, round_, index, proposed=block is not None)
            self.rounds.append(record)
            if block is None:
                continue
            accepting = [v for v in self.validators if v.app.process_proposal(block)]
            record.accepted_power = sum(v.power for v in accepting)
            if 3 * record.accepted_power <= 2 * self.total_power:
                continue
            record.committed = True
            self._commit(block, round_, accepting)
            return block
        raise RuntimeError(f"no block committed at height {height} in {self.max_rounds} rounds")

    def run(self, blocks: int) -> list[Block]:
        return [self.step() for _ in range(blocks)]

    def _commit(self, block: Block, round_: int, voters: list[SimValidator]) -> None:
        votes = []
        for v in voters:  # each precommits with its extension; the others check it
            ext = v.extension(block)
            if all(other.app.verify_vote_extension(ext, block.hash) for other in self.validators):
                votes.append(make_vote(v.key, ext, block.height, round_, self.chain_id))
        for v in self.validators:
            v.app.finalize_block(block)
            v.app.commit()
            recheck(v.app, v.pool, block)
        commit = {"height": block.height, "round": round_, "votes": votes}
        for v in self.validators:
            v.last_commit = commit
        self.commit_round = round_

    def results(self, block: Block) -> list[list[int]]:
        """The result codes of ``block`` on each validator, from its committed store."""
        return [[code for code, _ in v.store.get(block.height)["results"]] for v in self.validators]


__all__ = ["Round", "SimValidator", "SimulatedNetwork"]
