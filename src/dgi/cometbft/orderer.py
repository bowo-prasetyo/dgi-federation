"""The registry's ordering layer on CometBFT validators (ADR 0007 §19, build step 2, part 2).

:class:`NetworkOrderer` stands in for :class:`dgi.orderer.SingleValidatorOrderer` behind
:class:`dgi.registry.LocalRegistry`, so the workflow runner, the evaluation and the experiments
run unchanged on a network of validators:

* **Operations** go to every running validator through RPC (``broadcast_tx_sync``), as a client
  sends them (§10.6.3 item 8): to all at once, through one sender per validator that keeps the
  client's order, so a validator that does not answer delays only its own sends. An operation
  refused by CheckTx everywhere is returned refused,
  with no block, as on the single-validator orderer. One that is admitted is waited for: the
  call returns its result in the block that holds it.
* **Reads** come from a **follower**: an :class:`dgi.orderer.Application` of the client's own,
  which takes no part in consensus. It runs every committed block it reads from a validator,
  in order, empty ones included, through ``FinalizeBlock`` and ``Commit``. Each block's header
  carries the app hash after the block before it; the follower checks its own against it, so
  the state it serves is the chain's, block for block.
* **Time** passes by itself (§17.2): in clock mode :meth:`advance` waits for blocks; in replay
  mode the runner's beacon rounds are operations like any other.

:func:`start_network_orderer` starts four local validators for one federation
(:mod:`dgi.cometbft.net`) and returns their orderer. ``DGI_ORDERER=cometbft`` makes
:func:`dgi.config.build_federation` use it.
"""

from __future__ import annotations

import atexit
import collections
import os
import queue
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from ..consensus import ConsensusParams, Genesis, hash_bytes, hash_text
from ..orderer import Application, Block, BlockStore
from ..registry import Result, StateMachine
from .net import LocalNet

ORDERER_ENV = "DGI_ORDERER"
INTERVAL_ENV = "DGI_COMETBFT_BLOCK_INTERVAL_MS"
DIR_ENV = "DGI_COMETBFT_DIR"
KEEP_ENV = "DGI_COMETBFT_KEEP"
DEFAULT_INTERVAL_MS = 100
# How long a refused operation waits for the validators' answers: one RPC timeout, with room.
ANSWER_WAIT = 15.0


class _Ticket:
    """The answers of one operation's sends, as they arrive from the validators' senders."""

    def __init__(self, validators: list[int]) -> None:
        self.validators = validators
        self.answers: dict[int, tuple[int, str] | str] = {}
        self.cond = threading.Condition()

    def answer(self, i: int, value: tuple[int, str] | str) -> None:
        with self.cond:
            self.answers[i] = value
            self.cond.notify_all()

    def admitted(self) -> bool:
        return any(not isinstance(a, str) and a[0] == 0 for a in self.answers.values())

    def complete(self) -> bool:
        return len(self.answers) == len(self.validators)


class _Sender:
    """Sends a client's operations to one validator, in the order the client sent them. Each
    validator has its own, so a validator that does not answer delays only its own operations
    (ADR 0007 §19.1 item 1)."""

    def __init__(self, net: LocalNet, i: int, log: collections.deque) -> None:
        self.net, self.i, self.log = net, i, log
        self.queue: queue.Queue[tuple[str, _Ticket] | None] = queue.Queue()
        self.thread = threading.Thread(target=self._run, name=f"dgi-send-{i}", daemon=True)
        self.thread.start()

    def put(self, tx: str, ticket: _Ticket) -> None:
        self.queue.put((tx, ticket))

    def close(self) -> None:
        self.queue.put(None)

    def _run(self) -> None:
        while (item := self.queue.get()) is not None:
            tx, ticket = item
            try:
                answer = self.net.broadcast(tx, self.i)
            except Exception as e:  # noqa: BLE001  (a sender must outlive one bad call)
                answer = f"validator {self.i}: {e}"
            self.log.append((self.i, answer))
            ticket.answer(self.i, answer)


class AgreementError(RuntimeError):
    """The validators, or the follower and the chain, disagree on a state hash."""


class NetworkOrderer:
    """Submit operations to CometBFT validators and serve committed state from a follower."""

    # Heights pass while an operation waits for its block, so the registry sends requests, not
    # payloads prepared for the next height (§11.2).
    requests_only = True

    def __init__(self, net: LocalNet, genesis: Genesis, view_path: Path | None = None, *,
                 clock: bool = False, timeout: float = 120) -> None:
        self.net, self.genesis, self.clock, self.timeout = net, genesis, clock, timeout
        self.network_id = genesis.chain_id
        self.app = Application(genesis.chain_id, BlockStore(None, genesis.chain_id, "application"), view_path,
                               genesis=genesis)
        self.lock = threading.RLock()
        self.app_hashes: dict[int, str] = {0: self.app.info()[1]}  # height -> the follower's app hash after it
        self.checked = 0  # the highest height whose app hash a later header confirmed

    @property
    def machine(self) -> StateMachine:
        return self.app.machine

    # -- the validators -----------------------------------------------------------------
    def _running(self) -> list[int]:
        running = [i for i in range(self.net.n) if self.net.nodes[i].running]
        if not running:
            raise RuntimeError("no validator is running")
        return running

    def _source(self) -> int:
        return self._running()[0]

    # -- following ----------------------------------------------------------------------
    def follow(self, until: int | None = None) -> list[tuple[Block, list[Result]]]:
        """Run every committed block after the follower's height, up to ``until`` (by default the
        height the source validator's application has committed). Returns them with their results.

        Not the height CometBFT reports: it saves a block before its application commits it, and
        a follower ahead of the validators' applications lets a client build an operation on a
        state their CheckTx does not have yet, which every validator would refuse."""
        with self.lock:
            source = self._source()
            top = self.net.committed(source) if until is None else until
            out = []
            while self.app.info()[0] < top:
                height = self.app.info()[0] + 1
                raw = self.net.block(height, source)
                self._confirm(height - 1, raw["app_hash"])
                _, app_hash = self.app.info()
                block = Block(chain_id=self.network_id, height=height, last_block_hash=self.app.last_block_hash,
                              last_app_hash=app_hash, last_commit_round=int(raw["last_commit_round"]),
                              txs=tuple(raw["txs"]), engine_hash=hash_text(bytes.fromhex(raw["hash"])))
                with self.app.lock:
                    results, app_hash = self.app.finalize_block(block)
                    self.app.commit()
                self.app_hashes[height] = app_hash
                out.append((block, results))
            return out

    def _confirm(self, height: int, header_app_hash: str) -> None:
        """Block ``height + 1``'s header names the app hash after ``height``: it must be ours."""
        if height < 1:
            return
        ours = hash_bytes(self.app_hashes[height]).hex().upper()
        if header_app_hash.upper() != ours:
            raise AgreementError(f"the chain's app hash after height {height} is {header_app_hash}, the follower's "
                                 f"{ours}")
        self.checked = max(self.checked, height)

    # -- clients (§3.3) -----------------------------------------------------------------
    def _sender(self, i: int) -> _Sender:
        senders = self.__dict__.setdefault("senders", {})
        if i not in senders:
            log = self.__dict__.setdefault("sent", collections.deque(maxlen=1000))
            senders[i] = _Sender(self.net, i, log)
        return senders[i]

    def close(self) -> None:
        """Stop the senders, once each has sent what it holds."""
        for sender in self.__dict__.pop("senders", {}).values():
            sender.close()

    def submit(self, tx: str, *, wait: float = ANSWER_WAIT) -> Result:
        """CheckTx on every running validator, as a client sends a deadline-sensitive operation
        to every validator (§10.6.3 item 8): each validator reports from its own mempool, so an
        operation one validator admits but does not pass on is still reported, and forced, by
        the others (§10.6.4).

        The operation goes to every validator at once, each through its own sender, which keeps
        the order the client sent its operations in (a signer's sequence must arrive in order).
        A validator that does not answer delays only its own sends. Admitted as soon as any
        validator admits it (code 0): the other sends go on, and their answers are kept in
        ``sent``. Otherwise, once every validator has answered or ``wait`` seconds have passed,
        the first refusal, in validator order; raises only if no validator refused or admitted
        it, naming each failure."""
        running = self._running()
        ticket = _Ticket(running)
        for i in running:
            self._sender(i).put(tx, ticket)
        with ticket.cond:
            ticket.cond.wait_for(lambda: ticket.admitted() or ticket.complete(), timeout=wait)
            answers = dict(ticket.answers)
        if any(not isinstance(a, str) and a[0] == 0 for a in answers.values()):
            return Result(0)
        errors = []
        for i in running:
            answer = answers.get(i, f"validator {i}: no answer within {wait:g} s")
            if isinstance(answer, str):
                errors.append(answer)
            else:
                return Result(answer[0], answer[1])
        raise RuntimeError("no validator could be reached: " + "; ".join(errors))

    def execute(self, tx: str) -> Result:
        """Submit an operation and wait for the block that holds it: its result in that block."""
        with self.lock:
            checked = self.submit(tx)
            if not checked.applied:
                return checked
            end = time.monotonic() + self.timeout
            while True:
                for block, results in self.follow():
                    if tx in block.txs:
                        return results[block.txs.index(tx)]
                if time.monotonic() > end:
                    raise TimeoutError(f"an admitted operation was not committed within {self.timeout} s")
                time.sleep(0.02)

    def advance(self, blocks: int = 1) -> None:
        """Clock mode: wait for ``blocks`` more blocks, and follow them."""
        if not self.clock:
            raise RuntimeError("replay mode makes no empty blocks: the runner advances heights with beacon rounds")
        with self.lock:
            target = self.app.info()[0] + blocks
            self.net.wait(lambda: self.net.committed(self._source()) >= target, self.timeout, f"height {target}")
            self.follow(target)

    # -- agreement (§9 item 3) ---------------------------------------------------------------
    def check_agreement(self, *indices: int) -> int:
        """Every validator named (every running one by default) holds, at every height the follower
        has run but the last, a header naming the follower's app hash. Returns the heights checked."""
        with self.lock:
            top = self.app.info()[0]
            for i in indices or self._running():
                self.net.wait_height(top, i, timeout=self.timeout)
                for low in range(1, top + 1, 20):
                    high = min(top, low + 19)
                    metas = self.net.rpc(i, "blockchain", minHeight=low, maxHeight=high)["block_metas"]
                    for meta in metas:
                        h = int(meta["header"]["height"])
                        if h >= 2:
                            ours = hash_bytes(self.app_hashes[h - 1]).hex().upper()
                            if meta["header"]["app_hash"].upper() != ours:
                                raise AgreementError(f"validator {i}'s header at height {h} names app hash "
                                                     f"{meta['header']['app_hash']}, the follower's is {ours}")
            return top - 1


# -- a network per federation -----------------------------------------------------------------

_current: dict[str, Any] = {}


def _stop_current() -> None:
    entry = _current.pop("run", None)
    if entry is None:
        return
    orderer, directory = entry
    try:
        orderer.follow()
        orderer.check_agreement()
    finally:
        orderer.close()
        orderer.net.stop()
        if not os.environ.get(KEEP_ENV):
            shutil.rmtree(directory, ignore_errors=True)


def _at_exit() -> None:
    try:
        _stop_current()
    except AgreementError as e:  # the run's results are not the chain's: fail the process
        print(f"error: {e}", flush=True)
        os._exit(3)


atexit.register(_at_exit)


def start_network_orderer(network_id: str, view_path: Path | None = None, *, clock: bool = False,
                          validators: int = 4) -> NetworkOrderer:
    """Start ``validators`` local CometBFT validators for one federation and return their orderer.

    One network runs at a time: starting one first stops the last, after checking that its
    validators agree with what its follower served; so does the end of the process. The block
    interval is ``DGI_COMETBFT_BLOCK_INTERVAL_MS`` (100 ms by default), and the directories go
    under ``DGI_COMETBFT_DIR`` (a temporary directory by default), removed unless
    ``DGI_COMETBFT_KEEP`` is set."""
    from .app import load_genesis

    _stop_current()
    interval = int(os.environ.get(INTERVAL_ENV) or DEFAULT_INTERVAL_MS)
    base = os.environ.get(DIR_ENV)
    if base:
        Path(base).mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="dgi-cometbft-", dir=base or None))
    params = ConsensusParams(vote_extensions=True, block_interval_ms=interval)
    net = LocalNet(directory / "net", network_id, n=validators, params=params).init()
    try:
        net.start()
        net.wait_ready()
        orderer = NetworkOrderer(net, load_genesis(net.nodes[0].home / "config" / "genesis.json"), view_path,
                                 clock=clock)
    except BaseException:
        net.stop()
        raise
    _current["run"] = (orderer, directory)
    return orderer


def stop_network() -> None:
    """Stop the running network, after checking agreement (see :func:`start_network_orderer`)."""
    _stop_current()


__all__ = ["ORDERER_ENV", "AgreementError", "NetworkOrderer", "start_network_orderer", "stop_network"]
