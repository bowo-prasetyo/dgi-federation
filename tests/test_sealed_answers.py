"""Calibration on tasks without a check: sealed answers, scored after the reveal (ADR 0001 §18)."""

import json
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
NOCHECK = ROOT / "benchmarks" / "nocheck-confirm.jsonl"
CONFIG = ROOT / "configs" / "pool-mock.toml"


@pytest.fixture(scope="module")
def tasks():
    return load_tasks(NOCHECK)[:6]


@pytest.fixture
def fed(tasks):
    return build_federation(load_config(CONFIG), tasks)


def _commit(reg, cal, *, sealed=True):
    key = KeyPair.generate()
    secret = calibration.seal(cal, set_id="cal-1", supplier_id="supplier-1", sealed=sealed)
    reg.commit_calibration(calibration.build_commit(
        reg.network_id, set_id="cal-1", supplier_id="supplier-1", key=key, salt=secret["salt"],
        task_hashes=secret["task_hashes"], sealed_tasks=secret.get("sealed_tasks")))
    return secret, key


def _reveal(reg, secret, key, **override):
    s = {**secret, **override}
    reg.reveal_calibration(calibration.build_reveal(
        reg.network_id, set_id=s["set_id"], supplier_id=s["supplier_id"], key=key, salt=s["salt"],
        task_hashes=s["task_hashes"], sealed_tasks=s.get("sealed_tasks")))


def _score_all(fed, results):
    for r in results:
        wf = fed.registry.workflow(r.workflow_id)
        if wf.syntheses:
            fed.registry.score_calibration(calibration.build_score(
                fed.registry.network_id, wf.workflow_id, wf.syntheses[0]["inputs"], fed.store))


def _answers(fed, wf):
    inputs = wf.syntheses[0]["inputs"]
    return {role: json.loads(fed.store.get(inputs[role]["content_hash"]))["answer"]
            for role in ("hypothesis", "derivation")}


def test_sealed_answers_score_nodes_on_tasks_without_a_check(fed, tasks):
    secret, key = _commit(fed.registry, tasks)
    results = [fed.workflow.run(t) for t in tasks]
    before = json.loads(json.dumps(fed.registry.state.records))
    # A task without a check gives no calibrated review and no right or wrong answer.
    assert all(c["calibrated"] == 0 for n in before["review"].values() for c in n.values())
    _reveal(fed.registry, secret, key)
    _score_all(fed, results)

    by_id = {t.task_id: t for t in tasks}
    expected_right = expected_wrong = calibrated = 0
    for r in results:
        wf = fed.registry.workflow(r.workflow_id)
        if not wf.syntheses:
            continue
        task = by_id[wf.body["task_id"]]
        for role, answer in _answers(fed, wf).items():
            right = calibration.score_answer(task, answer)
            assert wf.sealed_score[role] is right
            expected_right += right is True
            expected_wrong += right is False
        calibrated += wf.sealed_score["hypothesis"] is not None
    after = fed.registry.state.records
    counters = [c for node in after["contribution"].values() for role in node.values() for c in role.values()]
    assert sum(c.get("sealed_right", 0) for c in counters) == expected_right
    assert sum(c.get("sealed_wrong", 0) for c in counters) == expected_wrong
    assert expected_right and expected_wrong  # the mock answers both ways, so both are exercised
    assert sum(c["calibrated"] for n in after["review"].values() for c in n.values()) == calibrated
    # The base counts were made by the synthesis and are not counted again.
    assert sum(c["reviews"] for n in after["review"].values() for c in n.values()) == \
        sum(c["reviews"] for n in before["review"].values() for c in n.values())
    fed.registry.verify_log()  # anyone replaying the ledger gets the same records


def test_a_score_must_carry_the_answers_the_nodes_signed(fed, tasks):
    secret, key = _commit(fed.registry, tasks[:1])
    r = fed.workflow.run(tasks[0])
    wf = fed.registry.workflow(r.workflow_id)
    payload = calibration.build_score(fed.registry.network_id, wf.workflow_id, wf.syntheses[0]["inputs"], fed.store)
    with pytest.raises(RegistryError, match="not in a revealed calibration set"):
        fed.registry.score_calibration(payload)  # not before the reveal
    _reveal(fed.registry, secret, key)
    forged = json.loads(payload["contents"]["hypothesis"])
    forged["answer"] = tasks[0].reference["accepted_answers"][0] + " (changed)"
    bad = {**payload, "contents": {**payload["contents"], "hypothesis": json.dumps(forged)}}
    with pytest.raises(RegistryError, match="not the one its node signed"):
        fed.registry.score_calibration(bad)
    fed.registry.score_calibration(payload)
    with pytest.raises(RegistryError, match="already scored|duplicate operation"):
        fed.registry.score_calibration(payload)


def test_a_set_without_sealed_answers_cannot_be_scored(fed, tasks):
    secret, key = _commit(fed.registry, tasks[:1], sealed=False)
    r = fed.workflow.run(tasks[0])
    _reveal(fed.registry, secret, key)
    wf = fed.registry.workflow(r.workflow_id)
    with pytest.raises(RegistryError, match="sealed answers"):
        fed.registry.score_calibration(calibration.build_score(
            fed.registry.network_id, wf.workflow_id, wf.syntheses[0]["inputs"], fed.store))


def test_the_reveal_must_unseal_the_committed_answers(fed, tasks):
    secret, key = _commit(fed.registry, tasks[:2])
    for t in tasks[:2]:
        fed.workflow.run(t)
    h = secret["task_hashes"][0]
    changed = {**secret["sealed_tasks"], h: {**secret["sealed_tasks"][h], "reference": {"accepted_answers": ["1066"]}}}
    with pytest.raises(RegistryError, match="does not match its commitment"):
        _reveal(fed.registry, secret, key, sealed_tasks=changed)
    other = {**secret["sealed_tasks"], h: {**secret["sealed_tasks"][h], "prompt": "another question"}}
    with pytest.raises(RegistryError, match="not the task with that hash"):
        _reveal(fed.registry, secret, key, sealed_tasks=other)
    with pytest.raises(RegistryError, match="does not match its commitment"):
        _reveal(fed.registry, {k: v for k, v in secret.items() if k != "sealed_tasks"}, key)
    _reveal(fed.registry, secret, key)


def test_tasks_with_a_check_are_not_scored_twice(tasks):
    math = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:1]
    fed = build_federation(load_config(CONFIG), math)
    secret, key = _commit(fed.registry, math)
    r = fed.workflow.run(math[0])
    _reveal(fed.registry, secret, key)
    wf = fed.registry.workflow(r.workflow_id)
    with pytest.raises(RegistryError, match="has an objective check"):
        fed.registry.score_calibration(calibration.build_score(
            fed.registry.network_id, wf.workflow_id, wf.syntheses[0]["inputs"], fed.store))


def test_unanswered_or_undecidable_answers_are_not_scored(tasks):
    t = tasks[0]
    assert calibration.score_answer(t, None) is None
    assert calibration.score_answer(t, t.reference["accepted_answers"][0]) is True
    assert calibration.score_answer(t, t.mock["distractors"][0]) is False


def test_the_cli_commits_sealed_runs_reveals_and_scores(tmp_path):
    state, cal = tmp_path / "state", tmp_path / "cal.jsonl"
    lines = [line for line in NOCHECK.read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("//")]
    cal.write_text("\n".join(lines[:3]) + "\n", encoding="utf-8")
    network = load_config(CONFIG).network_id

    def dgi(*args):
        return subprocess.run([sys.executable, "-m", "dgi.cli", *args], capture_output=True, text=True, check=False)

    secret = tmp_path / "private" / "cal.json"
    r = dgi("calibration", "commit", "--state-dir", str(state), "--network-id", network, "--secret", str(secret),
            "--tasks", str(cal), "--set-id", "cal-1", "--supplier-id", "supplier-1", "--sealed")
    assert r.returncode == 0, r.stderr
    r = dgi("run", "--config", str(CONFIG), "--tasks", str(cal), "--state-dir", str(state))
    assert r.returncode == 0, r.stderr
    r = dgi("calibration", "score", "--state-dir", str(state), "--network-id", network)
    assert r.returncode == 0 and "scored 0 workflows" in r.stdout, r.stderr  # nothing to score before the reveal
    r = dgi("calibration", "reveal", "--state-dir", str(state), "--network-id", network, "--secret", str(secret))
    assert r.returncode == 0 and "answers unsealed" in r.stdout, r.stderr
    r = dgi("calibration", "score", "--state-dir", str(state), "--network-id", network)
    assert r.returncode == 0 and "scored 3 workflows" in r.stdout, r.stderr
    r = dgi("verify-ledger", "--state-dir", str(state), "--network-id", network)
    assert r.returncode == 0 and "3 scored on sealed answers" in r.stdout, r.stdout + r.stderr


def test_a_missing_answer_is_settled_by_the_synthesis_and_its_pair_still_counts():
    """A missing answer fails even on a task without a check, so the synthesis has already counted
    it: the review's calibration and the failed contribution. The sealed score must not count those
    again, and must count the pair, as a complete check would (found by the first real runs,
    docs/results/sealed-answers.md)."""
    from dgi.providers import ProviderError
    from dgi.records import definitive

    cal = load_tasks(NOCHECK)[:12]
    fed = build_federation(load_config(CONFIG), cal)
    silent = fed.nodes["node-a"].provider

    def no_answer(task, *, sample=0):
        raise ProviderError("simulated outage")
    silent.solve = no_answer

    secret, key = _commit(fed.registry, cal)
    results = [fed.workflow.run(t) for t in cal]
    _reveal(fed.registry, secret, key)
    _score_all(fed, results)

    cases = []
    for r in results:
        wf = fed.registry.workflow(r.workflow_id)
        checks = {c["subject"]: c for c in wf.syntheses[0]["record"]["objective_checks"]}
        if definitive(checks["hypothesis"]) is False and wf.sealed_score["derivation"] is not None:
            cases.append(wf)
    assert cases, "node-a should hold the hypothesis role in some of these workflows"
    for wf in cases:
        assert wf.sealed_score["hypothesis"] is None  # no answer: the sealed score leaves it to the synthesis
    result = calibration.audit(fed.registry, fed.store, cal, "cal-1")
    assert result["passed"], result
    assert result["totals"]["settled_by_synthesis"] >= len(cases)
    der = fed.registry.workflow(cases[0].workflow_id).syntheses[0]["inputs"]["derivation"]["checkpoint_id"]
    der_node = fed.registry.state.checkpoints[der]["participants"][0]["node_id"]
    assert fed.registry.state.records["pairing"][der_node]["general"]["pairs"] >= 1
