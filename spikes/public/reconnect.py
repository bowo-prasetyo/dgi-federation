"""How long validators stay apart after a cut is over (ADR 0020 §14). Four run on this machine as ``dgi setup`` leaves them, and tell each
other their addresses. Each can be reached only through a proxy, which sees from the system's table who calls. Two and two are cut apart,
with every connection ended, and then the line is back. It lists when one half tried to reach the other meanwhile: had the line been back
at any moment of the cut, they would have stayed apart until the next of these. Linux only. Needs CometBFT:

    DGI_COMETBFT_BIN=... python spikes/public/reconnect.py CUT_SECONDS [LONGEST_PAUSE, such as 30s; 0s: no limit]

It starts eight processes, so run at most two at a time on four cores."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

from dgi.cometbft.net import LocalNet, _free_ports
from dgi.consensus import ConsensusParams

LOOP = asyncio.new_event_loop()
CUT, OPEN, TRIES = False, {}, []


def caller(net: LocalNet, port: int) -> int | None:
    """The node whose process has the connection from this local port."""
    rows = [line.split() for line in Path("/proc/net/tcp").read_text().splitlines()[1:]]
    inode = next((r[9] for r in rows if int(r[1].split(":")[1], 16) == port), None)
    for node in net.nodes:
        try:
            held = os.listdir(f"/proc/{node.cmt.pid}/fd")
        except (AttributeError, OSError):  # not started, or stopped
            continue
        for fd in held:
            try:
                if os.readlink(f"/proc/{node.cmt.pid}/fd/{fd}") == f"socket:[{inode}]":
                    return node.index
            except OSError:
                continue
    return None


async def pump(reader, writer) -> None:
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()


def proxy(net: LocalNet, j: int, port: int) -> None:
    async def connected(reader, writer) -> None:
        i = caller(net, writer.get_extra_info("peername")[1])
        across, ends = i is None or (i < 2) != (j < 2), [writer]
        try:
            if across and CUT:
                TRIES.append(time.monotonic())
                return
            there, back = await asyncio.open_connection("127.0.0.1", net.nodes[j].p2p)
            ends.append(back)
            OPEN[writer] = (across, ends)
            await asyncio.wait([LOOP.create_task(pump(reader, back)), LOOP.create_task(pump(there, writer))], return_when=asyncio.FIRST_COMPLETED)
        except OSError:
            pass
        finally:
            OPEN.pop(writer, None)
            for w in ends:
                w.transport.abort()
    asyncio.run_coroutine_threadsafe(asyncio.start_server(connected, "127.0.0.1", port), LOOP).result()


async def part() -> None:
    global CUT
    CUT = True
    for across, ends in list(OPEN.values()):
        for w in ends if across else ():
            w.transport.abort()


def main(seconds: float, longest: str = "0s") -> None:
    global CUT
    threading.Thread(target=LOOP.run_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as directory:
        net = LocalNet(Path(directory) / "net", "apart", params=ConsensusParams(vote_extensions=True, block_interval_ms=1000)).init()
        ports = _free_ports(4)
        for node in net.nodes:
            peers = ",".join(f"{net._node_id(o)}@127.0.0.1:{ports[o.index]}" for o in net.nodes if o is not node)
            net._configure(node, "", {("p2p", "persistent_peers"): f'"{peers}"', ("p2p", "external_address"): f'"127.0.0.1:{ports[node.index]}"',
                                      ("p2p", "persistent_peers_max_dial_period"): f'"{longest}"',
                                      ("consensus", "peer_gossip_sleep_duration"): '"100ms"'})
            proxy(net, node.index, ports[node.index])
        try:
            net.start()
            net.wait(lambda: net.height(0) >= 5, 90, "the fifth block")
            time.sleep(40)  # until they have told each other their addresses
            asyncio.run_coroutine_threadsafe(part(), LOOP).result()
            parted = time.monotonic()
            time.sleep(5)
            stood = [net.height(i) for i in range(4)]
            time.sleep(seconds - 5)
            assert [net.height(i) for i in range(4)] == stood, "the cut let something through"
            CUT, began = False, time.monotonic()
            net.wait(lambda: net.height(0) >= max(stood) + 2, 3600, "a block after the cut")
            tries = sorted({round(t - parted) for t in TRIES})
            pauses = [(b - a, a) for a, b in zip([0, *tries], [*tries, round(began - parted)])]
            print(json.dumps({"cut_s": seconds, "longest_pause": longest, "apart_after_it_s": round(time.monotonic() - began),
                              "longest_without_a_try_s": max(pauses)[0], "from_s": max(pauses)[1], "tries_at_s": tries}), flush=True)
        finally:
            net.close()


if __name__ == "__main__":
    main(float(sys.argv[1]), *sys.argv[2:])
