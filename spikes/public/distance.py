"""How long a block takes when validators are far from each other (ADR 0020 §2.3). Four run on this machine, and the traffic of each
pair goes through a proxy that holds it back for a while, each way. Loss and limits on bandwidth are left out. Needs CometBFT:

    DGI_COMETBFT_BIN=... python spikes/public/distance.py DELAY_MS [BLOCK_INTERVAL_MS] [SECONDS]

It starts eight processes, so run at most two at a time on four cores."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import threading
import time
from pathlib import Path

from dgi.cometbft.net import LocalNet, _free_ports
from dgi.consensus import ConsensusParams

LOOP = asyncio.new_event_loop()


async def pump(reader, writer, delay: float) -> None:
    held: asyncio.Queue = asyncio.Queue()

    async def release() -> None:
        try:
            while (item := await held.get()) is not None:
                await asyncio.sleep(max(0.0, item[0] - LOOP.time()))
                writer.write(item[1])
                await writer.drain()
        except OSError:  # the other side has gone
            pass
        writer.close()

    task = LOOP.create_task(release())
    try:
        while data := await reader.read(65536):
            held.put_nowait((LOOP.time() + delay, data))
    except OSError:
        pass
    held.put_nowait(None)
    await asyncio.wait([task])


def proxy(target: int, delay: float) -> int:
    async def connected(reader, writer) -> None:
        try:
            there, back = await asyncio.open_connection("127.0.0.1", target)
        except OSError:  # not up yet: the peer tries again
            writer.close()
            return
        await asyncio.gather(pump(reader, back, delay), pump(there, writer, delay))

    port = _free_ports(1)[0]
    asyncio.run_coroutine_threadsafe(asyncio.start_server(connected, "127.0.0.1", port), LOOP).result()
    return port


class FarApart(LocalNet):
    delay = 0.0

    def _configure(self, node, peers, extra=None) -> None:
        super()._configure(node, peers, extra)
        if extra is None:  # one connection for each pair, through the proxy; the other settings as between machines
            peers = ",".join(f"{self._node_id(o)}@127.0.0.1:{proxy(o.p2p, self.delay)}" for o in self.nodes if o.index > node.index)
            super()._configure(node, "", {("p2p", "persistent_peers"): f'"{peers}"', ("p2p", "pex"): "false",
                                          ("consensus", "peer_gossip_sleep_duration"): '"100ms"'})


def main(delay_ms: float, interval_ms: int = 1000, seconds: float = 30) -> None:
    threading.Thread(target=LOOP.run_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as directory:
        net = FarApart(Path(directory) / "net", "far-apart", params=ConsensusParams(vote_extensions=True, block_interval_ms=interval_ms))
        net.delay = delay_ms / 1000
        net.init()
        try:
            net.start()
            net.wait(lambda: net.height(0) >= 5, 90, "the fifth block")
            first, began = net.height(0), time.monotonic()
            time.sleep(seconds)
            last, took = net.height(0), time.monotonic() - began
            blocks = [net.block(h) for h in range(first + 1, last + 1)]
            print(json.dumps({"delay_ms": delay_ms, "interval_ms": interval_ms, "blocks": len(blocks),
                              "ms_per_block": round(1000 * took / len(blocks)), "second_rounds": sum(b["last_commit_round"] > 0 for b in blocks),
                              "signed_by_all": sum(len(b["signers"]) == 4 for b in blocks)}), flush=True)
        finally:
            net.close()


if __name__ == "__main__":
    main(float(sys.argv[1]), *(int(x) for x in sys.argv[2:]))
