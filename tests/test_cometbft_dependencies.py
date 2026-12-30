"""The dependency report against real failures, on CometBFT v0.40.1 (ADR 0014 §3.2, §6 checks 12 and 16).

Four validators and three gateways, as processes of their own, at two declared providers. Everything at the one is
killed, and later everything at the other. Each time, what the report said comes true.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_gateway_network import Deployment, _until
from test_ledger_gateways import keys_of

from dgi.affiliations import KINDS
from dgi.gateway import GatewayRefused
from dgi.validators import build_affiliation

# Provider -> its validators and its gateways. Gateway i has a full node of its own, number 4 + i.
NORTH, SOUTH = "north.example", "south.example"
AT = {NORTH: ((3,), (0,)), SOUTH: ((0, 1, 2), (1, 2))}


def _declare(d: Deployment, operator_id: str, key, **said) -> None:
    d.commit("declareAffiliation", build_affiliation(
        d.cfg.network_id, operator_id=operator_id, operator_key=key, group=None, version=1,
        dependencies={**{kind: [] for kind in KINDS}, **said}))


def _kill(d: Deployment, provider: str) -> None:
    validators, gateways = AT[provider]
    for i in gateways:
        d.procs[i].kill()
        d.procs[i].wait(timeout=20)
    d.net.stop(*validators, *(4 + i for i in gateways))


def _revive(d: Deployment, provider: str) -> None:
    validators, gateways = AT[provider]
    d.net.start(*validators, *(4 + i for i in gateways))
    d.net.wait_ready()
    for i in gateways:
        d.serve(i)
    top = d.net.committed(validators[0])
    _until("gateways that follow the chain again", lambda: all(_height(d, i) > top for i in range(3)))


def _height(d: Deployment, i: int) -> int:
    try:
        return d.remote(i, attempts=1).standing("x")["height"]
    except (OSError, GatewayRefused):
        return -1


def _command(d: Deployment, validator: int) -> tuple[int, dict]:
    """``dgi dependencies`` on the blocks of a stopped validator."""
    blocks = d.net.nodes[validator].app_home / "application.sqlite"
    out = subprocess.run([sys.executable, "-m", "dgi.cli", "dependencies", "--genesis", str(d.genesis_file), "--blocks",
                          str(blocks)], capture_output=True, text=True, timeout=60, check=False)
    assert out.stdout, out.stderr
    return out.returncode, json.loads(out.stdout)


def test_what_the_report_says_of_a_provider_comes_true_when_it_fails(cfg, tasks, tmp_path, monkeypatch):  # noqa: F811
    d = Deployment(cfg, tasks, tmp_path, monkeypatch, 3, copies=2)
    try:
        registry, run = d.fed.registry, d.fed.workflow.run
        for provider, (validators, gateways) in AT.items():
            for i in validators:
                _declare(d, d.net.validator_operator(i), d.net.operator_key(i), hosting=[provider])
            for i in gateways:
                _declare(d, d.listed[i]["operator_id"], keys_of(d.ids[i])[0], hosting=[provider])
        for op, key in d.fed.operator_keys.items():
            if op in {rec.operator_id for rec in registry.state.nodes.values()}:
                _declare(d, op, key)  # on a machine of its own
        last = d.net.committed(0) + 1  # the last declaration is in this block or before it
        d.net.wait(lambda: all(d.net.committed(i) >= last for i in range(4)), timeout=60, what="every validator to have them")
        _until("the declarations at every gateway", lambda: all(_height(d, i) >= last for i in range(3)))

        # The one provider fails. What its validator has on its disk says what that stops: nothing.
        _kill(d, NORTH)
        code, report = _command(d, 3)
        rows = {x["name"]: x for x in report["kinds"]["hosting"]["names"]}
        assert set(rows) == {NORTH, SOUTH} and all(x["disclosed"] == x["worst"] for x in rows.values()), report["flags"]
        north, south = rows[NORTH]["disclosed"], rows[SOUTH]["disclosed"]
        assert (north["blocks"], north["new_work"], north["no_draw"]) == (False, False, [])
        assert (south["blocks"], south["new_work"], south["no_draw"]) == (True, True, [])
        assert code == 1 and len(report["flags"]) == 1 and SOUTH in report["flags"][0]
        # Workflows complete without it.
        result = run(tasks[0])
        wf = registry.any_workflow(result.workflow_id)
        assert wf.withdrawals == [] and wf.syntheses
        for cp in (e["entry"]["payload"] for e in registry.machine.entries if e["entry"]["operation"] == "recordCheckpoint"):
            assert set(cp["storage"]["receipts"]) == {"gw-1", "gw-2"}  # the two that are left, though they share a provider

        # It is back, and a workflow is left open once every role has done its part.
        _revive(d, NORTH)

        def gone(*a):
            raise KeyboardInterrupt
        monkeypatch.setattr(d.fed.workflow, "_reveal", gone)
        with pytest.raises(KeyboardInterrupt):
            run(tasks[1])
        wid = next(reversed(registry.state.workflows))
        kept = {cp["artifact"]["content_hash"]: set(cp["storage"]["receipts"])
                for cp in (registry.state.checkpoints[c] for c in registry.state.checkpoints_by_workflow[wid].values())}
        # Each author had the choice again, and took gateways at two providers.
        assert len(kept) == 3 and all("gw-0" in who and len(who) == 2 for who in kept.values()), kept
        next_one = d.assign(tasks[2])
        _until("gateways that know the grants", lambda: all(_height(d, i) >= registry.height for i in range(3)))

        # The other fails.
        _kill(d, SOUTH)
        time.sleep(1.0)  # a block may have been on its way
        top = d.net.committed(3)
        with pytest.raises(GatewayRefused):
            d.access(next_one, "hypothesis").put(b"an answer")
        time.sleep(3.0)  # ten blocks' time
        assert d.net.committed(3) == top  # no block
        d.net.stop(3)
        _, report = _command(d, 3)
        says = next(x for x in report["kinds"]["hosting"]["names"] if x["name"] == SOUTH)["disclosed"]
        assert says["blocks"] and says["new_work"] and says["lost_artifacts"] == []
        for digest in kept:  # and each artifact is still there, at the provider that is left
            assert (d.state_dir(0) / "artifacts" / "sha256" / digest[7:9] / digest[7:]).exists()

        d.net.start(3)
        _revive(d, SOUTH)
        d.net.wait_height(top + 3, 0)  # with it, the chain goes on
    finally:
        d.close()
