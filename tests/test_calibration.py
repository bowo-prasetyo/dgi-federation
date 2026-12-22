"""Hidden calibration sets (ADR 0001 §17): committed before they run, revealed after."""

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from dgi import calibration
from dgi.config import build_federation, load_config
from dgi.keys import KeyPair
from dgi.registry import LocalRegistry, RegistryError
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def tasks():
    return load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:4]


@pytest.fixture
def fed(tasks):
    return build_federation(load_config(ROOT / "configs" / "pool-mock.toml"), tasks)


def supplier(fed, supplier_id="supplier-1"):
    """The supplier's key, registered once by the operator of the federation's requester (ADR 0007
    §33.3 item 1)."""
    key = KeyPair.from_seed(hashlib.sha256(f"test supplier|{supplier_id}".encode()).digest())
    if supplier_id not in fed.registry.state.supplier_operators:
        fed.register_supplier(supplier_id, key)
    return key


def _commit(fed, cal, key=None, set_id="cal-1"):
    reg = fed.registry
    key = key or supplier(fed)
    secret = calibration.seal(cal, set_id=set_id, supplier_id="supplier-1")
    reg.commit_calibration(calibration.build_commit(reg.network_id, set_id=set_id, supplier_id="supplier-1",
                                                    key=key, salt=secret["salt"],
                                                    task_hashes=secret["task_hashes"]))
    return secret, key


def _reveal(reg, secret, key, **override):
    s = {**secret, **override}
    reg.reveal_calibration(calibration.build_reveal(reg.network_id, set_id=s["set_id"], supplier_id=s["supplier_id"],
                                                    key=key, salt=s["salt"], task_hashes=s["task_hashes"]))


def test_a_set_committed_before_it_runs_and_revealed_after_labels_its_workflows(fed, tasks):
    cal, live = tasks[:2], tasks[2:]
    secret, key = _commit(fed, cal)
    results = {t.task_id: fed.workflow.run(t) for t in [cal[0], live[0], cal[1], live[1]]}  # mixed with live work
    # Until the reveal, nothing marks them.
    assert all(fed.registry.workflow(r.workflow_id).calibration_set is None for r in results.values())
    _reveal(fed.registry, secret, key)
    labelled = {wid for wid, wf in fed.registry.state.workflows.items() if wf.calibration_set == "cal-1"}
    assert labelled == {results[t.task_id].workflow_id for t in cal}
    assert fed.registry.state.calibration_sets["cal-1"]["revealed"]["workflows"] == sorted(labelled)
    fed.registry.verify_log()  # anyone replaying the ledger checks the same


def test_a_set_cannot_be_revealed_before_all_its_tasks_have_run(fed, tasks):
    secret, key = _commit(fed, tasks[:2])
    fed.workflow.run(tasks[0])
    with pytest.raises(RegistryError, match="has not run"):
        _reveal(fed.registry, secret, key)


def test_a_task_seen_before_the_commitment_spoils_the_set(fed, tasks):
    fed.workflow.run(tasks[0])  # this task ran before anyone committed to it
    secret, key = _commit(fed, tasks[:1])
    fed.workflow.run(tasks[0])
    with pytest.raises(RegistryError, match="registered before the commitment"):
        _reveal(fed.registry, secret, key)


def test_the_reveal_must_match_the_commitment_and_its_supplier(fed, tasks):
    secret, key = _commit(fed, tasks[:2])
    for t in tasks[:2]:
        fed.workflow.run(t)
    with pytest.raises(RegistryError, match="does not match its commitment"):
        _reveal(fed.registry, secret, key, salt="0" * 64)
    with pytest.raises(RegistryError, match="does not match its commitment"):
        _reveal(fed.registry, secret, key, task_hashes=secret["task_hashes"][:1] + ["sha256:" + "f" * 64])
    with pytest.raises(RegistryError, match="invalid calibration reveal signature"):
        _reveal(fed.registry, secret, KeyPair.generate())
    with pytest.raises(RegistryError, match="already exists"):
        _commit(fed, tasks[:1])
    _reveal(fed.registry, secret, key)
    with pytest.raises(RegistryError, match="already revealed|duplicate operation"):
        _reveal(fed.registry, secret, key)


def test_the_cli_commits_runs_and_reveals_a_set(tmp_path, tasks):
    state, cal = tmp_path / "state", tmp_path / "cal.jsonl"
    lines = [line for line in (ROOT / "benchmarks" / "math-120.jsonl").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("//")]
    cal.write_text("\n".join(lines[:2]) + "\n", encoding="utf-8")
    cfg = ROOT / "configs" / "pool-mock.toml"
    network = load_config(cfg).network_id

    def dgi(*args):
        return subprocess.run([sys.executable, "-m", "dgi.cli", *args], capture_output=True, text=True, check=False)

    secret = tmp_path / "private" / "cal.json"
    r = dgi("calibration", "commit", "--state-dir", str(state), "--network-id", network, "--secret", str(secret),
            "--tasks", str(cal), "--set-id", "cal-1", "--supplier-id", "supplier-1", "--config", str(cfg))
    assert r.returncode == 0, r.stderr
    assert (secret.stat().st_mode & 0o077) == 0 and (secret.parent / "cal.json.key").exists()
    r = dgi("run", "--config", str(cfg), "--tasks", str(cal), "--state-dir", str(state))
    assert r.returncode == 0, r.stderr
    r = dgi("calibration", "reveal", "--state-dir", str(state), "--network-id", network, "--secret", str(secret))
    assert r.returncode == 0 and "2 workflows labelled" in r.stdout, r.stderr
    r = dgi("verify-ledger", "--state-dir", str(state), "--network-id", network)
    assert r.returncode == 0 and "1 committed, 1 revealed" in r.stdout, r.stderr
    assert LocalRegistry(network, state / "registry.jsonl").state.calibration_sets["cal-1"]["revealed"]
