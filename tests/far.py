"""Validators that are far from each other, for the tests (ADR 0020 §3.4 item 21): a network whose every pair of nodes is joined
by a line of its own, with a delay, lost packets and cuts. All of it runs on one machine.

A line carries a TCP connection, so a lost packet doesn't lose anything for CometBFT: it arrives late, and holds up all that was sent
after it. A line does what TCP does: what is lost is sent again after a pause, which doubles each time. It always waits for that
pause, where real TCP often notices sooner, so a line is somewhat worse than a real one with the same loss. A cut loses everything,
until it is over, and then nothing moves before the next try either. Or it is ``broken``: connections end, and new ones are refused."""

from __future__ import annotations

import asyncio
import random
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field

from faulty import FaultyNet

from dgi.cometbft.net import Node

PACKET = 1448  # bytes of data in a packet, on most lines
PAUSE, LONGEST = 0.2, 120.0  # seconds before the first new try, over the time there and back, and at most: Linux's
ROOM = 256 * 1024  # bytes on their way in one direction, before the sender has to wait


class Lines:
    """Lines between pairs of nodes, run by a thread of their own until :meth:`close`."""

    def __init__(self, delay: float = 0.0, jitter: float = 0.0, loss: float = 0.0, seed: int = 0) -> None:
        self.delay, self.jitter, self.loss = delay, jitter, loss
        self.lost = 0  # packets, or what was sent at once, that had to be sent again
        self._random = random.Random(seed)
        self._cut: dict[frozenset[int], bool] = {}  # pair -> whether its connections are broken, too
        self._open: dict[frozenset[int], set[asyncio.StreamWriter]] = {}
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()

    # -- what a test does with them ------------------------------------------------------------------------------
    def between(self, a: int, b: int, port: int) -> int:
        """A line for the pair ``a`` and ``b`` to ``port``, which one of them listens on: the port of its other end."""
        pair = frozenset((a, b))

        async def start() -> int:
            server = await asyncio.start_server(lambda r, w: self._connected(pair, port, r, w), "127.0.0.1", 0)
            return server.sockets[0].getsockname()[1]
        return asyncio.run_coroutine_threadsafe(start(), self._loop).result(10)

    def cut(self, *groups: Iterable[int], broken: bool = False) -> None:
        """From now on nothing passes between nodes of different groups, and everything within one. In place of an earlier cut."""
        parts = [set(g) for g in groups]
        pairs = {frozenset((a, b)) for i, one in enumerate(parts) for other in parts[i + 1:] for a in one for b in other}

        async def change() -> None:
            self._cut = dict.fromkeys(pairs, broken)
            for pair in pairs if broken else ():
                for writer in self._open.get(pair, ()):
                    writer.transport.abort()
        asyncio.run_coroutine_threadsafe(change(), self._loop).result(10)

    def heal(self) -> None:
        self.cut()

    def close(self) -> None:
        async def end() -> None:
            tasks = asyncio.all_tasks() - {asyncio.current_task()}
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._thread.is_alive():
            asyncio.run_coroutine_threadsafe(end(), self._loop).result(20)
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(20)
            self._loop.close()

    # -- how they work -------------------------------------------------------------------------------------------
    async def _connected(self, pair: frozenset[int], port: int, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        ends = {writer}
        try:
            if self._cut.get(pair):
                return
            there, back = await asyncio.open_connection("127.0.0.1", port)
            ends.add(back)
            self._open.setdefault(pair, set()).update(ends)
            await asyncio.gather(self._carry(pair, reader, back), self._carry(pair, there, writer))
        except OSError:  # nobody listens there yet, or an end has gone
            pass
        finally:
            self._open.get(pair, set()).difference_update(ends)
            for w in ends:
                w.transport.abort()

    async def _carry(self, pair: frozenset[int], reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One direction, until its sender ends it."""
        now, sent, passed = self._loop.time, asyncio.Queue(), asyncio.Queue()
        room, free = ROOM, asyncio.Event()

        async def read() -> None:
            nonlocal room
            data = b"-"
            while data:
                while room <= 0:
                    free.clear()
                    await free.wait()
                data = await reader.read(min(65536, room))
                room -= len(data)
                sent.put_nowait((now(), data))

        async def cross() -> None:
            last, data = 0.0, b"-"
            while data:
                at, data = await sent.get()
                pause = PAUSE + 2 * self.delay
                while pair in self._cut or self._random.random() >= (1 - self.loss) ** -(-len(data) // PACKET):
                    self.lost += 1
                    at = max(at, now()) + pause if pair in self._cut else at + pause
                    await asyncio.sleep(at - now())
                    pause = min(2 * pause, LONGEST)
                last = max(last, at + self.delay + self._random.uniform(0, self.jitter))  # in the order in which it was sent
                passed.put_nowait((last, data))

        async def deliver() -> None:
            nonlocal room
            data = b"-"
            while data:
                at, data = await passed.get()
                await asyncio.sleep(max(0.0, at - now()))
                if data:
                    writer.write(data)
                    await writer.drain()
                    room += len(data)
                    free.set()
            writer.write_eof()

        tasks = [self._loop.create_task(t) for t in (read(), cross(), deliver())]
        try:
            await asyncio.gather(*tasks)
        finally:
            for t in tasks:
                t.cancel()


@dataclass
class FarNet(FaultyNet):
    """A network whose nodes reach each other over ``lines`` alone: each pair has one connection, which the first of the two opens."""

    lines: Lines = field(default_factory=Lines)

    def _configure(self, node: Node, peers: str, extra: dict[tuple[str, str], str] | None = None) -> None:
        super()._configure(node, peers, extra)
        if extra is None:
            far = ",".join(f"{self._node_id(o)}@127.0.0.1:{self.lines.between(node.index, o.index, o.p2p)}"
                           for o in self.nodes if o.index > node.index)
            super()._configure(node, "", {("p2p", "persistent_peers"): f'"{far}"',
                                          ("p2p", "pex"): "false",  # else they tell each other their real addresses
                                          ("consensus", "peer_gossip_sleep_duration"): '"100ms"'})  # as between machines

    def close(self) -> None:
        super().close()
        self.lines.close()
