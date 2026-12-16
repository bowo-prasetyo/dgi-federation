"""The replay script that the "Replay a recording" workflow runs (.github/scripts/replay.sh)."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from dgi.config import load_config
from dgi.replay import record

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "replay.sh"
MOCK = ROOT / "configs" / "pool-mock.toml"  # mock models: recorded and replayed without a GPU

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("dgi") is None,
                                reason="needs bash and the dgi command")


def _set(dir_: Path, name: str, lines: list[str]) -> None:
    (dir_ / f"{name}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def recordings(tmp_path_factory):
    from dgi.tasks import load_tasks

    tmp = tmp_path_factory.mktemp("replay")
    bench = tmp / "benchmarks"
    bench.mkdir()
    lines = [line for line in (ROOT / "benchmarks" / "math-60.jsonl").read_text().splitlines()
             if line.strip() and not line.startswith("//")]
    _set(bench, "measured", lines[:2])
    _set(bench, "warm", lines[2:4])
    nocheck = [line for line in (ROOT / "benchmarks" / "nocheck-confirm.jsonl").read_text().splitlines()
               if line.strip() and not line.startswith("//")]
    _set(bench, "nocheck", nocheck[:4])
    cfg = load_config(MOCK)
    for name, folder in (("measured", "pool-cache-measured"), ("warm", "pool-cache-warm"),
                         ("nocheck", "pool-cache-nocheck")):
        record(cfg, load_tasks(bench / f"{name}.jsonl"), tmp / "fetched" / folder)
    return tmp


def _run(tmp: Path, out: str, **env) -> subprocess.CompletedProcess:
    base = {"FETCHED": str(tmp / "fetched"), "RECORDING": "pool-cache-measured", "SET": "measured", "POOL": "5",
            "OUT": str(tmp / out), "BENCHMARKS": str(tmp / "benchmarks"), "SEEDS": "2", "CONFIG": str(MOCK)}
    # Reports go to stdout, as on any machine, not to a GitHub job summary when the tests run in CI.
    outer = {k: v for k, v in os.environ.items() if k != "GITHUB_STEP_SUMMARY"}
    return subprocess.run(["bash", str(SCRIPT)], cwd=ROOT, capture_output=True, text=True,
                          env={**outer, **base, **env}, check=False)


def test_a_maths_replay_writes_every_report_without_the_sandbox(recordings):
    r = _run(recordings, "plain", CONFIGURATIONS="D,F")
    assert r.returncode == 0, r.stderr
    out = recordings / "plain"
    for report in ("eval/report.md", "reviews/reviews.md", "gating/gating.md", "experiment/experiment.md"):
        assert (out / report).exists(), report
    assert not (out / "code-config.toml").exists()  # code execution stays off
    assert "warming up" not in r.stdout


def test_records_carried_over_replay_the_warm_up_first(recordings):
    r = _run(recordings, "warm", CONFIGURATIONS="F", WARM_UP_SET="warm", WARM_UP_RECORDING="pool-cache-warm")
    assert r.returncode == 0, r.stderr
    assert "warming up on" in r.stdout and "pool-cache-warm" in r.stdout
    experiment = json.loads((recordings / "warm" / "experiment" / "experiment.json").read_text())
    assert experiment  # the measured tasks only; the warm-up is not counted
    assert (recordings / "warm" / "experiment" / "experiment.md").exists()


@pytest.mark.parametrize(("env", "message"), [
    ({"WARM_UP_SET": "warm"}, "go together"),
    ({"POOL": "6"}, "does not match POOL=6"),
    ({"RECORDING": "../elsewhere"}, "must be a folder name"),
    ({"CODE": "yes"}, "CODE must be true or false"),
    ({"SEALED": "yes"}, "SEALED must be true or false"),
    ({"ACCEPTANCE": "lenient"}, "ACCEPTANCE must be one of: default strict reviewed high_stakes"),
    ({"PAIR_CEILING": "yes"}, "PAIR_CEILING must be true or false"),
    ({"SET": "no-such-set"}, "no task set"),
])
def test_bad_inputs_stop_before_any_replay(recordings, env, message):
    r = _run(recordings, "bad", **env)
    assert r.returncode != 0 and message in r.stderr


def test_a_sealed_replay_scores_the_set_and_checks_it(recordings):
    """ADR 0001 §18 on a recording: commit sealed, run, reveal, score, audit (docs/results/sealed-answers.md)."""
    r = _run(recordings, "sealed", RECORDING="pool-cache-nocheck", SET="nocheck", SEALED="true")
    assert r.returncode == 0, r.stdout + r.stderr
    out = recordings / "sealed" / "sealed"
    result = json.loads((out / "sealed.json").read_text())
    assert result["passed"] and result["totals"]["scored"] == 4
    assert "scored 0 workflows" in r.stdout  # nothing before the reveal
    assert "**PASSED**" in r.stdout
    assert not list(out.rglob("calibration.json*"))  # the secret is not among the reports


def test_a_strict_replay_registers_the_policy_and_reports_every_policy(recordings):
    """ADR 0003: the same recording, with the strict acceptance policy (docs/results/acceptance-policy.md)."""
    r = _run(recordings, "strict", RECORDING="pool-cache-nocheck", SET="nocheck", ACCEPTANCE="strict")
    assert r.returncode == 0, r.stdout + r.stderr
    report = json.loads((recordings / "strict" / "eval" / "report.json").read_text())
    assert report["acceptance"]["policy_name"] == "strict" and report["acceptance"]["above_default"] == 0
    assert "## Acceptance (ADR 0003)" in r.stdout


def test_the_pair_ceiling_learns_from_the_warm_up_recording(recordings):
    """ADR 0001 §19: the ceiling analysis, with rescue learned on the warm-up set."""
    r = _run(recordings, "pairs", PAIR_CEILING="true", WARM_UP_SET="warm", WARM_UP_RECORDING="pool-cache-warm")
    assert r.returncode == 0, r.stdout + r.stderr
    result = json.loads((recordings / "pairs" / "pairs" / "pairs.json").read_text())
    acc = result["accuracy"]
    assert result["learn_tasks"] == 2 and set(acc) >= {"uniform", "h_rule", "hindsight_best", "oracle"}
    assert acc["uniform"] <= acc["hindsight_best"] <= acc["oracle"] and acc["best_pair"] <= acc["oracle"]
    assert "# Pair ceiling" in r.stdout


def test_a_high_stakes_replay_runs_the_experiment_with_a_third_solver(recordings):
    """ADR 0005: every named policy is accepted by the script (found when the first runs refused
    high_stakes), and the experiment registers it, asks a third solver and scores the default beside it."""
    r = _run(recordings, "high", RECORDING="pool-cache-nocheck", SET="nocheck", ACCEPTANCE="high_stakes",
             CONFIGURATIONS="F", SEEDS="2")
    assert r.returncode == 0, r.stdout + r.stderr
    exp = json.loads((recordings / "high" / "experiment" / "experiment.json").read_text())
    assert exp["acceptance"] == "high_stakes"  # found when the first experiment ignored --acceptance
    measures = exp["configurations"]["F"]["measures"]
    assert measures["agreed"]["mean"] > 0 and measures["third_asked"]["mean"] == measures["agreed"]["mean"]
    assert measures["model_calls"]["mean"] > 3 * exp["tasks"]
    report = json.loads((recordings / "high" / "eval" / "report.json").read_text())
    assert report["acceptance"]["policy_name"] == "high_stakes" and report["acceptance"]["above_default"] == 0
