"""A first network, started by its people as ``docs/join/starting-a-network.md`` says (ADR 0020 §3.3, check 11 of §6): every
command of that page is run as it is written, each person in a directory of its own, with keys that nobody else ever has.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version."""

from __future__ import annotations

import json
import os
import re
import time

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft_guide import GUIDE, STAYS, Newcomer, blocks
from test_gateway_network import HOST, hold_ports

from dgi.beacon import quicknet
from dgi.cometbft.app import load_genesis
from dgi.cometbft.net import FullNode, write_settings
from dgi.do import file_hash
from dgi.keys import public_of

PAGE = GUIDE / "starting-a-network.md"
VALIDATORS, MEMBERS, CHECKERS = ["ada", "bo", "cy", "di"], ["m0", "m1", "m2", "m3", "m4"], ["k0", "k1"]
TEXTS = ("document.md", "constitution.md", "member-criteria.md", "validator-criteria.md")


def wait(what: str, predicate, timeout: float = 90):
    end = time.monotonic() + timeout
    while not (found := predicate()):
        assert time.monotonic() < end, f"no {what} after {timeout} s"
        time.sleep(0.3)
    return found


# A short name: it is part of the path of each node's socket, which may have 107 bytes.
def test_a_group_starts(tmp_path):
    make, make_validators, plan, sign, collect, check, setup, start = blocks(PAGE)  # every command of the page, in its order
    assert STAYS.search(start) and not any(STAYS.search(b) for b in (make, make_validators, plan, sign, collect, check, setup))
    people = {o: Newcomer(tmp_path / o, {"OPERATOR": o, "BLOCK_MS": "1500"}) for o in (*VALIDATORS, *MEMBERS, *CHECKERS)}

    def run(who: str, block: str) -> str:
        code, said = people[who].run(block)
        assert code == 0, said
        return said
    try:
        for o in people:
            run(o, make)
        for o in VALIDATORS:
            run(o, make_validators)
        # What they give to the one who writes the choices: public parts alone.
        public = {o: public_of(p.dir / "operator.key")[0] for o, p in people.items()}
        example = json.loads((GUIDE / "genesis-choices.example.json").read_text())
        first = people["m0"]
        (first.dir / "choices.json").write_text(json.dumps({
            **example, "genesis_time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "validators": [{"operator_id": o, "operator_public_key": public[o], "public_key": public_of(people[o].dir / "validator.json")[0], "power": 1}
                           for o in VALIDATORS],
            "members": [{"operator_id": o, "public_key": public[o]} for o in MEMBERS],
            "checker_operators": [{"operator_id": o, "public_key": public[o]} for o in CHECKERS]}))
        for t in TEXTS:
            (first.dir / t).write_text(f"the text of {t}\n")
        run("m0", plan)
        unsigned = (first.dir / "genesis.json").read_bytes()
        (first.dir / "signed").mkdir()
        for o, p in people.items():
            (p.dir / "genesis.json").write_bytes(unsigned)
            for t in TEXTS:
                (p.dir / t).write_bytes((first.dir / t).read_bytes())
            said = run(o, sign)
            assert "at 1500 ms a block, as measured" in said and "= validator-criteria.md" in said
            if o == "di":  # not yet: a node doesn't start, or get a directory, before everybody has signed
                continue
            (first.dir / "signed" / f"{o}.json").write_bytes((p.dir / "genesis.json").read_bytes())
        (first.dir / "genesis.json").write_bytes(unsigned)
        code, said = first.run(collect)
        assert code == 1 and "Not signed yet: di" in said
        (tmp_path / "early").mkdir()
        late = Newcomer(tmp_path / "early" / "di", {"GENESIS_HASH": file_hash(str(first.dir / "genesis.json"))})
        (late.dir / "genesis.json").write_bytes((first.dir / "genesis.json").read_bytes())
        (late.dir / "validator.json").write_bytes((people["di"].dir / "validator.json").read_bytes())
        (late.dir / "validator.json").chmod(0o600)
        code, said = late.run(setup)
        assert code == 1 and "operator di hasn't signed the genesis" in said and not (late.dir / "node").exists(), said

        (first.dir / "signed" / "di.json").write_bytes((people["di"].dir / "genesis.json").read_bytes())
        published = re.search(r"sha256:[0-9a-f]{64}", run("m0", collect))[0]
        genesis = (first.dir / "genesis.json").read_bytes()
        assert published == file_hash(str(first.dir / "genesis.json"))
        ports, ids = hold_ports(2 * len(VALIDATORS)), {}
        at = {o: (ports[2 * i].getsockname()[1], ports[2 * i + 1].getsockname()[1]) for i, o in enumerate(VALIDATORS)}
        for o, (p2p, rpc) in at.items():
            p = people[o]
            (p.dir / "genesis.json").write_bytes(genesis)
            run(o, check)
            p.env["GENESIS_HASH"] = published
            # Four nodes on one machine: ports of their own, and addresses that are all the same.
            said = run(o, f"{setup.rstrip()} --listen {HOST}:{p2p} --rpc-port {rpc}\n")
            assert "public, and 11 operators signed it" in said
            write_settings(p.dir / "node" / "config" / "config.toml", {("p2p", "allow_duplicate_ip"): "true", ("p2p", "addr_book_strict"): "false"})
            ids[o] = re.search(r"the node's id\s+([0-9a-f]{40})", said)[1]
            (p.dir / "validator.json").unlink()
        for s in ports:
            s.close()
        logs = {}
        for o in VALIDATORS:
            people[o].env["PEER"] = ",".join(f"{ids[x]}@{HOST}:{at[x][0]}" for x in VALIDATORS if x != o)
            logs[o] = people[o].leave_running(start)

        def answers(o: str) -> FullNode | None:
            assert people[o].running[0].poll() is None, logs[o].read_text()
            try:
                node = FullNode(f"http://{HOST}:{at[o][1]}")
                return node if int(node.rpc(0, "status")["sync_info"]["latest_block_height"]) >= 4 else None
            except (OSError, RuntimeError, ValueError):
                return None
        nodes = {o: wait(f"fourth block at {o}", lambda o=o: answers(o)) for o in VALIDATORS}
        made = load_genesis(people["ada"].dir / "node" / "config" / "genesis.json")
        assert made.public and made.beacon == quicknet() and {n.rpc(0, "status")["node_info"]["network"] for n in nodes.values()} == {made.chain_id}
        assert len({n.rpc(0, "block", height="3")["block"]["header"]["app_hash"] for n in nodes.values()}) == 1
        signed = {s["validator_address"] for h in ("3", "4") for s in nodes["bo"].rpc(0, "commit", height=h)["signed_header"]["commit"]["signatures"] if s["signature"]}
        assert signed and signed <= {v.address for v in made.validators}
        # Each key is where it was made, and in no other person's directory.
        mine = {(people[o].dir / "node" / "config" / "priv_validator_key.json").read_bytes() for o in VALIDATORS}
        assert len(mine) == 4 and {public_of(people[o].dir / "node" / "config" / "priv_validator_key.json")[0] for o in VALIDATORS} == \
            {v["public_key"] for v in json.loads((first.dir / "choices.json").read_text())["validators"]}
        # The peers are kept: one of them starts again without naming any.
        assert people["cy"].close() == [0]
        people["cy"].running.clear()
        logs["cy"] = people["cy"].leave_running("dgi start --home node")
        top = int(nodes["ada"].rpc(0, "status")["sync_info"]["latest_block_height"])
        wait("blocks after it is back", lambda: (n := answers("cy")) and int(n.rpc(0, "status")["sync_info"]["latest_block_height"]) > top)
    finally:
        for p in people.values():
            p.close()
