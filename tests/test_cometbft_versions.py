"""A new version of the software on four CometBFT validators (ADR 0016 §3.3, checks 17 and 19 of §6). The second release is a
copy of this one's source that knows version 2, under which the ledger's state differs. Skipped unless ``DGI_COMETBFT_BIN``
names a ``cometbft`` binary of the pinned version."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import Chain, cfg, tasks  # noqa: F401 (fixtures)
from test_cometbft_members import ASKED, KEYS, TEXT
from test_cometbft_validators import _commit

import dgi
from dgi.canonical import hash_value
from dgi.cli import main
from dgi.cometbft.orderer import NetworkOrderer
from dgi.consensus import ConsensusParams, Governance
from dgi.gateway.source import FullNodeSource
from dgi.keys import KeyPair
from dgi.registry import CODE_APPLIED
from dgi.rule_changes import (
    PROPOSE,
    READY,
    REVIEW,
    VOTE,
    build_change_vote,
    build_review,
    build_rule_change,
    change_id,
)
from dgi.validators import _signed
from dgi.versions import EXIT_UNKNOWN, FIRST, UnknownVersion

LATE = 4  # a node that joins from a snapshot
EVERY = 20  # heights between two snapshots


def second_release(directory: Path, voted: str | None = None, mark: str = "since version 2") -> dict[str, str]:
    """The environment variables of a process that runs the second release; or a later one, that names the one ``voted``
    on; or, with another ``mark``, a build that calls itself version 2 too and gives other results."""
    shutil.copytree(Path(dgi.__file__).parent, directory / "dgi", ignore=shutil.ignore_patterns("__pycache__"))
    known, settle = "KNOWN: dict[int, tuple[str, ...]] = {1: ()}", "        self._settle(self._block.height)\n"
    marks = ("        if self.version >= 2:\n"
             f"            self.state.rule_proposers[{mark!r}] = {{'number': self._block.height, 'open': None}}\n")
    knows = known.replace("}", f", 2: {(voted,) if voted else ()}}}")
    for name, old, new in (("versions.py", known, knows), ("registry.py", settle, settle + marks)):
        text = (directory / "dgi" / name).read_text()
        assert text.count(old) == 1
        (directory / "dgi" / name).write_text(text.replace(old, new))
    if voted:  # its libraries are others too, and it says that they replace those voted on (§14)
        path = directory / "dgi" / "libraries.json"
        listed = json.loads(path.read_text())
        libraries = listed["libraries"]
        own = {k: v for k, v in libraries.items() if k != "cffi"}
        path.write_text(json.dumps({**listed, "libraries": own, "replaces": [libraries]}))
    return {"PYTHONPATH": str(directory)}


def ask(env: dict[str, str], *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "dgi.cli", *args], env={**os.environ, **env}, capture_output=True, text=True,
                          timeout=100, check=False)


def test_a_version_starts_everywhere_at_once_and_an_old_release_stops_before_it(cfg, tasks, tmp_path, capsys):  # noqa: F811
    params = ConsensusParams(vote_extensions=True, block_interval_ms=200, setting_notice=2, setting_voting=30, setting_wait=2,
                             rule_notice=12, rule_voting=30, rule_wait=150)
    members = tuple((f"m-{i}", KEYS[f"m-{i}"].public) for i in range(5))
    chain = Chain(cfg, tasks, tmp_path / "net", params=params, governance=Governance(members, ASKED, TEXT), extra=1,
                  snapshot_interval=EVERY, snapshot_keep=10)  # so that the one being fetched is not dropped (ADR 0007 §35.9)
    net, net_id = chain.net, chain.net_id
    signers: dict[str, KeyPair] = {**KEYS, **{net.validator_operator(i): net.operator_key(i) for i in range(4)}}
    release = second_release(tmp_path / "release-2")
    said = json.loads(ask(release, "version").stdout)
    assert said["knows"] == {"1": [], "2": []}
    another = second_release(tmp_path / "another", mark="something else")
    later = second_release(tmp_path / "later", voted=said["source_hash"])
    assert "cffi" not in json.loads(ask(later, "version").stdout)["environment"]["libraries"]
    assert len({json.loads(ask(r, "version").stdout)["source_hash"] for r in (release, another, later)}) == 3

    def follower() -> FullNodeSource:
        return FullNodeSource(NetworkOrderer(net, chain.genesis()), lambda: 0)

    try:
        payload = build_rule_change(net_id, operator_id="m-0", operator_key=signers["m-0"], number=1,
                                    document_hash=hash_value("why"), changes=[{"name": "version", "from": FIRST, "to": {
                                        "number": 2, "source_hash": said["source_hash"], "environment": said["environment"]}}])
        cid, h = change_id(payload["body"]), _commit(chain, PROPOSE, payload)
        at = h + 12 + 30 + 150 + 1
        for op in ("m-1", net.validator_operator(1)):
            _commit(chain, REVIEW, build_review(net_id, operator_id=op, operator_key=signers[op], change_id=cid,
                                                review_hash=hash_value(op)))
        net.wait_height(h + 12, 0)
        for op in ("m-0", "m-1", "m-2", "m-3", *(net.validator_operator(i) for i in range(3))):
            _commit(chain, VOTE, build_change_vote(net_id, operator_id=op, operator_key=signers[op], change_id=cid, number=1,
                                                   vote="yes"))
        net.wait_height(h + 12 + 30 + 1, 0)
        for i in range(3):  # one after the other, the validators change to the new release, and the chain goes on
            net.stop(i)
            net.app_env[i] = release
            net.start(i)
            net.wait(lambda i=i: not net.rpc(i, "status")["sync_info"]["catching_up"], timeout=60, what="validator back")
            op = net.validator_operator(i)
            body = {"network_id": net_id, "operator_id": op, "change_id": cid, "number": 1, "version": 2,
                    "source_hash": said["source_hash"], "ready": True}
            _commit(chain, READY, _signed(net_id, READY, body, signers[op]))
        assert net.committed(0) < at - 1  # all of it during the wait
        assert net.commit(chain.checkpoint("hypothesis"))[2] == CODE_APPLIED  # a workflow is half done

        # Another build that calls itself version 2 says at once that it is the wrong one, and goes on until then.
        net.stop(3)
        net.app_env[3] = another
        net.start(3)
        warning = f"a new version of the software is accepted (change {cid}), and this node can't run it yet"
        net.wait(lambda: warning in (net.nodes[3].home / "app.out").read_text(), timeout=30, what="the warning")

        # It stops before the version's first block, with the reason, and the others go on.
        net.wait(lambda: net.nodes[3].app.poll() is not None, timeout=90, what="the other build to stop")
        assert net.nodes[3].app.returncode == EXIT_UNKNOWN
        assert f"block {at} is the first that this node can't judge" in (net.nodes[3].home / "app.out").read_text()
        net.stop(3)
        net.wait_height(at + 3, 0, 1, 2)
        assert net.commit(chain.checkpoint("derivation"), 0, 1, 2)[2] == CODE_APPLIED
        headers = {x: net.rpc(0, "block", height=x)["block"]["header"]["version"].get("app") for x in (1, at - 1, at, at + 2)}
        assert headers == {1: "1", at - 1: "1", at: "2", at + 2: "2"}
        source = follower()  # a gateway of the old release serves nothing more either
        with pytest.raises(UnknownVersion, match=f"block {at} "):
            source.look()
            source.sync()
            source.read(lambda *found: found)
        assert source.orderer.app.info()[0] == at - 1
        for env in (another, {}):  # started again, it says so at once; and so does the old release
            net.app_env[3] = env
            with pytest.raises(RuntimeError, match=f"exited with {EXIT_UNKNOWN}"):
                net.start(3)
            why = (net.nodes[3].home / "app.out").read_text().splitlines()[-1]
            assert ("calls itself version 2 too" in why) == bool(env) and said["source_hash"] in why
        blocks = net.nodes[3].app_home / "application.sqlite"
        genesis = net.nodes[3].home / "config" / "genesis.json"
        capsys.readouterr()
        assert main(["governance", "--genesis", str(genesis), "--blocks", str(blocks)]) == 1  # up to there it reads the ledger
        report = json.loads(capsys.readouterr().out)
        assert report["height"] == at - 1 and report["changes"][0]["ready_count"]["not_ready"] == [net.validator_operator(3)]

        # With a later release that names the one voted on it goes on where it stopped; and a new node starts from a snapshot of after the change.
        net.app_env[3], net.app_env[LATE] = later, release
        net.start(3)
        net.wait_height(at + 2 * EVERY, 0)
        net.state_sync(LATE, servers=(0, 1), trust_height=net.committed(0) - EVERY)
        net.start(LATE)
        last = net.committed(0) + 3
        net.wait(lambda: all(net.committed(i) >= last for i in (0, 1, 2, 3, LATE)), timeout=90, what="every node to have it")
        net.wait(lambda: not net.rpc(3, "status")["sync_info"]["catching_up"], timeout=60, what="validator 3 back")
        assert net.commit(chain.checkpoint("review"), 0, 1, 2, 3)[2] == CODE_APPLIED
        # Its snapshot can be of a height past ``last``, and of that height it never gets the block: only of those after it.
        net.wait(lambda: net.height(LATE) > 0, timeout=60, what="a block at the new node")
        top = net.height(LATE)
        net.wait(lambda: all(net.committed(i) >= top for i in (0, 1, 2, 3, LATE)), timeout=60, what="every node to have that one")
        assert len({net.rpc(i, "block", height=top)["block"]["header"]["app_hash"] for i in (0, 1, 2, 3, LATE)}) == 1
        restored = [json.loads(x) for x in (net.nodes[LATE].app_home / "abci.log").read_text().splitlines()]
        assert [e["height"] > at for e in restored if e["event"] == "restored"] == [True]
    finally:
        chain.close()
    # Check 19: the new release replays the blocks from before and after the change to the same app hashes; the old one can't.
    got = ask(release, "governance", "--genesis", str(genesis), "--blocks", str(blocks))
    report = json.loads(got.stdout)
    assert got.returncode == 0 and report["rules"]["version"]["since"] == at and report["height"] > at + 2 * EVERY
    assert [(c["status"], c["ended_at"]) for c in report["changes"]] == [("in_force", at)]
    assert ask(later, "governance", "--genesis", str(genesis), "--blocks", str(blocks)).stdout == got.stdout
    old = ask({}, "governance", "--genesis", str(genesis), "--blocks", str(blocks))
    assert old.returncode != 0 and f"block {at} is the first that this node can't judge" in old.stdout + old.stderr
