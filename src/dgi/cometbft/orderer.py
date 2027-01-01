"""The registry's ordering layer on CometBFT validators (ADR 0007 §19, build step 2, part 2).

:class:`NetworkOrderer` stands in for :class:`dgi.orderer.SingleValidatorOrderer` behind
:class:`dgi.registry.LocalRegistry`, so the workflow runner, the evaluation and the experiments
run unchanged on a network of validators:

* **Operations** go to every running validator through RPC (``broadcast_tx_sync``), as a client
  sends them (§10.6.3 item 8): to all at once, through one sender per validator that keeps the
  client's order, so a validator that does not answer delays only its own sends. An operation
  refused by CheckTx everywhere is returned refused,
  with no block, as on the single-validator orderer. One that is admitted is waited for: the
  call returns its result in the block that holds it. A refusal is returned only once every
  validator's answer is final: while one has not answered, or failed after the operation may
  have reached it, the outcome is undetermined, and the operation is watched until it is
  settled (:class:`SubmissionUndetermined`).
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
import fcntl
import os
import queue
import shutil
import tempfile
import threading
import time
import warnings
from pathlib import Path
from typing import Any

from ..consensus import ConsensusParams, Genesis, hash_bytes, hash_text
from ..orderer import NO_ANCESTOR, Application, Block, BlockStore, RecoveryError
from ..registry import Result, StateMachine
from .net import FullNode, LocalNet, Unsure

ORDERER_ENV = "DGI_ORDERER"
INTERVAL_ENV = "DGI_COMETBFT_BLOCK_INTERVAL_MS"
DIR_ENV = "DGI_COMETBFT_DIR"
KEEP_ENV = "DGI_COMETBFT_KEEP"
DEFAULT_INTERVAL_MS = 100
# How long submit waits for every validator's answer when none admits it: one RPC timeout, with room.
ANSWER_WAIT = 15.0
# How long close() waits for sends in progress to end: one RPC timeout (10 s), with room.
CLOSE_WAIT = 15.0
# Once the validators are stopped, how long a sender still in a call is waited for: a call to a
# stopped validator fails at once.
STOPPED_WAIT = 5.0


class SubmissionUndetermined(RuntimeError):
    """No validator has admitted an operation, and its outcome is not known yet: a validator
    has not answered, or failed after the operation may have reached it, and may still admit
    it. Not a refusal: the operation can still be committed, so a client must not act as if it
    were refused, for example by sending another operation with the same signer sequence."""

    def __init__(self, message: str, ticket: _Ticket) -> None:
        super().__init__(message)
        self.ticket = ticket


class OrdererClosed(RuntimeError):
    """An operation was submitted after the network orderer was closed."""


class ShutdownError(RuntimeError):
    """A sender was still running after its validators were stopped. The next network is not
    started while it runs: it could still open a connection, and a new validator may be given
    the port its own had."""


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

    def decide(self) -> Result | None:
        """The outcome, from the answers so far: admitted if any validator admitted it; the first
        refusal, in validator order, once every answer is final; None while it is undetermined.
        Raises if the operation reached no validator."""
        with self.cond:
            answers = dict(self.answers)
        if any(not isinstance(a, str) and a[0] == 0 for a in answers.values()):
            return Result(0)
        if len(answers) < len(self.validators) or any(isinstance(a, Unsure) for a in answers.values()):
            return None
        for i in self.validators:
            if not isinstance(answers[i], str):
                return Result(answers[i][0], answers[i][1])
        raise RuntimeError("no validator could be reached: " + "; ".join(answers[i] for i in self.validators))

    def describe(self, wait: float) -> str:
        with self.cond:
            answers = dict(self.answers)
        parts = []
        for i in self.validators:
            a = answers.get(i)
            if a is None:
                parts.append(f"validator {i}: no answer within {wait:g} s")
            elif isinstance(a, Unsure):
                parts.append(f"{a} (it may have arrived)")
            elif isinstance(a, str):
                parts.append(a)
            else:
                parts.append(f"validator {i}: code {a[0]}" + (f" ({a[1]})" if a[1] else ""))
        return "; ".join(parts)


class _Sender:
    """Sends a client's operations to one validator, in the order the client sent them. Each
    validator has its own, so a validator that does not answer delays only its own operations
    (ADR 0007 §19.1 item 1).

    :meth:`close` stops it: no send starts after that, and the operations still queued are
    dropped, each answered "not sent". The thread ends once a send in progress returns. ``put``
    and ``close`` hold the same lock, so an operation is either queued before the stop marker,
    and then dropped by the thread, or dropped at once: none is left behind the marker,
    unanswered."""

    def __init__(self, net: LocalNet, i: int, log: collections.deque) -> None:
        self.net, self.i, self.log = net, i, log
        self.queue: queue.Queue[tuple[str, _Ticket] | None] = queue.Queue()
        self.stopping = threading.Event()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._run, name=f"dgi-send-{i}", daemon=True)
        self.thread.start()

    def put(self, tx: str, ticket: _Ticket) -> None:
        with self.lock:
            if not self.stopping.is_set():
                self.queue.put((tx, ticket))
                return
        self._drop(ticket)

    def close(self) -> None:
        with self.lock:
            self.stopping.set()
            self.queue.put(None)

    def _drop(self, ticket: _Ticket) -> None:
        answer = f"validator {self.i}: not sent: the network was stopping"
        self.log.append((self.i, answer))
        ticket.answer(self.i, answer)

    def _run(self) -> None:
        while True:
            item = self.queue.get()
            try:
                if item is None:
                    return
                tx, ticket = item
                if self.stopping.is_set():
                    self._drop(ticket)
                    continue
                try:
                    answer = self.net.broadcast(tx, self.i)
                except Exception as e:  # noqa: BLE001  (a sender must outlive one bad call)
                    answer = Unsure(f"validator {self.i}: {e}")
                self.log.append((self.i, answer))
                ticket.answer(self.i, answer)
            finally:
                self.queue.task_done()


class AgreementError(RuntimeError):
    """The validators, or the follower and the chain, disagree on a state hash."""


def _hold(ledger: Path) -> Any:
    """Two followers must not write one ledger: the second is refused, for as long as the first runs."""
    ledger.parent.mkdir(parents=True, exist_ok=True)
    held = ledger.with_name(ledger.name + ".lock").open("w")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        held.close()
        raise RecoveryError(f"another process keeps its blocks in {ledger}: each needs a file of its own") from None
    return held


class NetworkOrderer:
    """Submit operations to CometBFT validators and serve committed state from a follower."""

    # Heights pass while an operation waits for its block, so the registry sends requests, not
    # payloads prepared for the next height (§11.2).
    requests_only = True
    _held: Any = None  # its ledger's lock, if it has a ledger

    def __init__(self, net: LocalNet | FullNode, genesis: Genesis, view_path: Path | None = None, *,
                 clock: bool = False, timeout: float = 120, ledger: Path | None = None) -> None:
        """``ledger``: a file of the follower's own for the blocks. Without one they stay in memory, and a follower that
        starts again fetches them all again: on a chain of weeks that is gigabytes, and most of an hour (ADR 0020 §13)."""
        self.net, self.genesis, self.clock, self.timeout = net, genesis, clock, timeout
        self.network_id = genesis.chain_id
        self._held = None if ledger is None else _hold(ledger)
        self.app = Application(genesis.chain_id, BlockStore(ledger, genesis.chain_id, "application", genesis.start),
                               view_path, genesis=genesis)
        if self.app.stateless:  # it follows from the first block
            raise RecoveryError(NO_ANCESTOR)
        if ledger is not None:
            self.app.load()
        self.lock = threading.RLock()
        # height -> the follower's app hash after it; with a ledger only that of the last height, which the next header confirms
        self.app_hashes: dict[int, str] = dict([self.app.info()])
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

    def catching_up(self) -> bool:
        """Whether the node the blocks come from is still fetching blocks the others have."""
        return bool(self.net.rpc(self._source(), "status")["sync_info"]["catching_up"])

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
                out.append(self.run(self.net.block(self.app.info()[0] + 1, source)))
            return out

    def run(self, raw: dict[str, Any]) -> tuple[Block, list[Result]]:
        """Run the block after the follower's height, as :meth:`dgi.cometbft.net.Rpc.block` gives it."""
        with self.lock:
            top, app_hash = self.app.info()
            height = top + 1
            self._confirm(top, raw["app_hash"])
            block = Block(chain_id=self.network_id, height=height, last_block_hash=self.app.last_block_hash,
                          last_app_hash=app_hash, last_commit_round=int(raw["last_commit_round"]),
                          txs=tuple(raw["txs"]), engine_hash=hash_text(bytes.fromhex(raw["hash"])),
                          misbehaviour=tuple(raw["misbehaviour"]),
                          signers=None if raw["signers"] is None else tuple(raw["signers"]),
                          time_ms=raw["time_ms"] if self.genesis.beacon is not None else None)
            with self.app.lock:
                results, app_hash = self.app.finalize_block(block)
                self.app.commit()
            if self._held is not None:
                self.app_hashes.clear()
            self.app_hashes[height] = app_hash
            return block, results

    def _confirm(self, height: int, header_app_hash: str) -> None:
        """Block ``height + 1``'s header names the app hash after ``height``: it must be ours."""
        if height < 1:  # a chain's own first header names no state before it; a branch's names what it starts from
            return
        ours = hash_bytes(self.app_hashes[height]).hex().upper()
        if header_app_hash.upper() != ours:
            raise AgreementError(f"the chain's app hash after height {height} is {header_app_hash}, the follower's "
                                 f"{ours}")
        self.checked = max(self.checked, height)

    # -- clients (§3.3) -----------------------------------------------------------------
    def _senders_lock(self) -> threading.Lock:
        return self.__dict__.setdefault("_senders_lock_", threading.Lock())

    def _sender(self, i: int) -> _Sender:
        """Validator ``i``'s sender, started the first time. Raises :class:`OrdererClosed` once
        :meth:`close` has been called: a sender started then would never be stopped."""
        with self._senders_lock():
            self._check_open()
            return self._sender_locked(i)

    def _check_open(self) -> None:
        if self.__dict__.get("closed"):
            raise OrdererClosed("the network orderer is closed: its validators are stopping or stopped; "
                                "the operation was not sent")

    def _sender_locked(self, i: int) -> _Sender:
        senders = self.__dict__.setdefault("senders", {})
        if i not in senders:
            log = self.__dict__.setdefault("sent", collections.deque(maxlen=1000))
            senders[i] = _Sender(self.net, i, log)
        return senders[i]

    def _fan_out(self, tx: str, ticket: _Ticket, running: list[int]) -> None:
        """Queue ``tx`` for every validator in ``running``, or for none. The senders lock is
        held across the whole fan-out, so :meth:`close` comes either before it, and
        :class:`OrdererClosed` is raised with nothing queued, or after it, and every copy is
        sent or answered "not sent". Never a part: a caller told the orderer is closed could
        take as never sent an operation a validator then commits. Queuing never blocks, and
        :meth:`close` takes a sender's own lock only after it has let this one go."""
        with self._senders_lock():
            self._check_open()
            for i in running:
                self._sender_locked(i).put(tx, ticket)

    def close(self, wait: float = CLOSE_WAIT) -> list[int]:
        """Stop the senders, and return once each has ended. No send starts after this is
        called: an operation still queued for a validator is dropped, and answered "not sent".
        By then every operation has its outcome (:meth:`execute` returns only once it has one),
        so what is dropped are copies still on their way to slow validators, which can no longer
        change the record. A send in progress is waited for, for up to ``wait`` seconds in all
        (an RPC call gives up after 10 s), so no sender outlives its network: none is left to
        send to a stopped validator, or to the next network's, which may be given the same
        ports. Returns the validators whose sender had not ended by then, with a warning; none
        is expected. Once closed, the orderer takes no more operations (:class:`OrdererClosed`).
        :func:`shut_down` stops the validators next, and refuses to go on while a sender
        still runs."""
        with self._senders_lock():
            self.__dict__["closed"] = True
            senders = self.__dict__.pop("senders", {})
            self.__dict__.setdefault("closed_senders", {}).update(senders)
        for sender in senders.values():
            sender.close()
        alive = self.wait_senders(wait)
        if self._held is not None:
            self._held.close()
        if alive:
            warnings.warn(f"senders still in an RPC call after {wait:g} s: validators {alive}", RuntimeWarning,
                          stacklevel=2)
        return alive

    def wait_senders(self, wait: float) -> list[int]:
        """Wait, for up to ``wait`` seconds in all, for the closed senders to end. Returns the
        validators whose sender still runs."""
        senders = self.__dict__.get("closed_senders", {})
        end = time.monotonic() + wait
        for sender in senders.values():
            sender.thread.join(timeout=max(0.0, end - time.monotonic()))
        return sorted(i for i, sender in senders.items() if sender.thread.is_alive())

    def submit(self, tx: str, *, wait: float = ANSWER_WAIT) -> Result:
        """CheckTx on every running validator, as a client sends a deadline-sensitive operation
        to every validator (§10.6.3 item 8): each validator reports from its own mempool, so an
        operation one validator admits but does not pass on is still reported, and forced, by
        the others (§10.6.4).

        The operation goes to every validator at once, each through its own sender, which keeps
        the order the client sent its operations in (a signer's sequence must arrive in order).
        A validator that does not answer delays only its own sends. Admitted as soon as any
        validator admits it (code 0): the other sends go on, and their answers are kept in
        ``sent``. A refusal only once every validator's answer is final: the first, in validator
        order. A refusal is final; so is a failure before the operation could arrive (the
        connection refused). If, when every validator has answered or ``wait`` seconds have
        passed, one has not answered, or failed after the operation may have reached it (a
        timeout, a connection cut off), raises :class:`SubmissionUndetermined`: that validator
        may still admit it. Raises ``RuntimeError`` if the operation reached no validator, and
        :class:`OrdererClosed`, with the operation sent to none, once :meth:`close` has been
        called."""
        running = self._running()
        ticket = _Ticket(running)
        self._fan_out(tx, ticket, running)
        with ticket.cond:
            ticket.cond.wait_for(lambda: ticket.admitted() or ticket.complete(), timeout=wait)
        result = ticket.decide()
        if result is None:
            raise SubmissionUndetermined("the operation's outcome is undetermined: " + ticket.describe(wait), ticket)
        return result

    def execute(self, tx: str) -> Result:
        """Submit an operation and wait for the block that holds it: its result in that block.
        A refusal is returned at once only if it is final. If the outcome is undetermined, the
        operation is watched, for up to ``timeout`` seconds: its result if it is committed; the
        refusal once every validator's answer is final and none admitted it; and if it is still
        undetermined then, :class:`SubmissionUndetermined`. A client never takes it as refused
        while a validator may still admit it."""
        with self.lock:
            try:
                checked, ticket = self.submit(tx), None
            except SubmissionUndetermined as e:
                checked, ticket = None, e.ticket
            if checked is not None and not checked.applied:
                return checked
            start = time.monotonic()
            while True:
                for block, results in self.follow():
                    if tx in block.txs:
                        return results[block.txs.index(tx)]
                decided = ticket.decide() if ticket is not None else checked
                if decided is not None and not decided.applied:
                    return decided
                if time.monotonic() - start > self.timeout:
                    if decided is None:
                        raise SubmissionUndetermined(
                            f"the operation's outcome is still undetermined after {self.timeout:g} s: "
                            + ticket.describe(self.timeout), ticket)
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
            top, start = self.app.info()[0], self.genesis.start
            for i in indices or self._running():
                self.net.wait_height(top, i, timeout=self.timeout)
                for low in range(start + 1, top + 1, 20):
                    high = min(top, low + 19)
                    metas = self.net.rpc(i, "blockchain", minHeight=low, maxHeight=high)["block_metas"]
                    for meta in metas:
                        h = int(meta["header"]["height"])
                        if h >= start + 2:
                            ours = hash_bytes(self.app_hashes[h - 1]).hex().upper()
                            if meta["header"]["app_hash"].upper() != ours:
                                raise AgreementError(f"validator {i}'s header at height {h} names app hash "
                                                     f"{meta['header']['app_hash']}, the follower's is {ours}")
            return top - start - 1


# -- a network per federation -----------------------------------------------------------------

_current: dict[str, Any] = {}


def shut_down(orderer: NetworkOrderer, directory: Path | None, *, wait: float | None = None,
              stopped_wait: float | None = None) -> None:
    """Stop a network: its senders first (no send starts after that; a send in progress is
    waited for, ``wait`` seconds), then its validators, which also ends a call still connected
    to one. A sender still running then is waited for ``stopped_wait`` seconds more; if one
    still runs, raises :class:`ShutdownError` and keeps the directory. No sender outlives its
    network: one paused before opening a connection could otherwise reach the next network's
    validators, which may be given the same ports."""
    alive = orderer.close(CLOSE_WAIT if wait is None else wait)
    orderer.net.stop()
    if alive:
        alive = orderer.wait_senders(STOPPED_WAIT if stopped_wait is None else stopped_wait)
    if alive:
        raise ShutdownError(f"the senders to validators {alive} were still running after the validators stopped; "
                            f"the next network is not started" + (f", and {directory} is kept" if directory else ""))
    if directory is not None and not os.environ.get(KEEP_ENV):
        shutil.rmtree(directory, ignore_errors=True)


def _finish_stopping() -> None:
    """Shut down the network whose agreement was checked and whose shutdown has not yet
    succeeded, if there is one. It stays tracked until its shutdown succeeds: a caller that
    catches :class:`ShutdownError` and starts another network gets the error again for as long
    as an old sender still runs, never a new network beside it. Closing and stopping again do
    nothing more; the senders are waited for again."""
    entry = _current.get("stopping")
    if entry is None:
        return
    shut_down(*entry)
    del _current["stopping"]


def _stop_current() -> None:
    _finish_stopping()
    entry = _current.pop("run", None)
    if entry is None:
        return
    orderer = entry[0]
    error: BaseException | None = None
    try:
        orderer.follow()
        orderer.check_agreement()
    except BaseException as e:  # noqa: BLE001  (stopped all the same, then raised)
        error = e
    _current["stopping"] = entry
    try:
        _finish_stopping()
    except ShutdownError as e:
        if error is None:
            raise
        error.add_note(str(e))
    if error is not None:
        raise error


def _at_exit() -> None:
    try:
        _stop_current()
    except AgreementError as e:  # the run's results are not the chain's: fail the process
        print(f"error: {e}", flush=True)
        os._exit(3)
    except ShutdownError as e:  # no next network follows: the process ends, and the sender with it
        print(f"warning: {e}", flush=True)


atexit.register(_at_exit)


def start_network_orderer(network_id: str, view_path: Path | None = None, *, clock: bool = False,
                          validators: int = 4,
                          checker_operators: tuple[tuple[str, str], ...] = (),
                          beacon: Any = None) -> NetworkOrderer:
    """Start ``validators`` local CometBFT validators for one federation and return their orderer.

    One network runs at a time: starting one first stops the last, after checking that its
    validators agree with what its follower served; so does the end of the process. The block
    interval is ``DGI_COMETBFT_BLOCK_INTERVAL_MS`` (100 ms by default), and the directories go
    under ``DGI_COMETBFT_DIR`` (a temporary directory by default), removed unless
    ``DGI_COMETBFT_KEEP`` is set. ``beacon``: a drand chain the genesis names (ADR 0009), else the
    stand-in."""
    from .app import load_genesis

    _stop_current()
    interval = int(os.environ.get(INTERVAL_ENV) or DEFAULT_INTERVAL_MS)
    base = os.environ.get(DIR_ENV)
    if base:
        Path(base).mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="dgi-cometbft-", dir=base or None))
    params = ConsensusParams(vote_extensions=True, block_interval_ms=interval)
    net = LocalNet(directory / "net", network_id, n=validators, params=params,
                   checker_operators=checker_operators, beacon=beacon).init()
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


__all__ = ["ORDERER_ENV", "AgreementError", "NetworkOrderer", "OrdererClosed", "ShutdownError", "shut_down",
           "start_network_orderer", "stop_network"]
