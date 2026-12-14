from pathlib import Path

from dgi.cli import main
from dgi.config import build_federation, load_config
from dgi.diversity import describe, independence, pair_relationships
from dgi.eval import ARMS, run_eval, to_markdown

ROOT = Path(__file__).resolve().parent.parent


def test_eval_report_shape(fed, tasks):
    report = run_eval(fed, tasks)
    assert set(report["summary"]) == set(ARMS)
    for arm in ARMS:
        s = report["summary"][arm]
        assert s["tasks"] == len(tasks)
        assert s["correct"] + s["wrong_but_accepted"] + s["abstained"] == len(tasks)
    assert report["ledger"]["replay_verified"]
    assert report["uses_mock_provider"]
    md = to_markdown(report)
    assert "Mock providers in use" in md and "federation" in md


def test_correlated_federation_is_flagged_and_measured(tasks):
    """Spec §16.4 scenario 5: one model family behind 'independent' nodes."""
    diverse = run_eval(build_federation(load_config(ROOT / "configs/genesis-mock.toml"), tasks), tasks)
    corr_fed = build_federation(load_config(ROOT / "configs/correlated-mock.toml"), tasks)
    correlated = run_eval(corr_fed, tasks)

    phi_d = diverse["error_correlation"]["hypothesis_vs_derivation"]
    phi_c = correlated["error_correlation"]["hypothesis_vs_derivation"]
    assert phi_c > phi_d

    assert "reproduced" in diverse["federation_status_counts"]
    assert "reproduced" not in correlated["federation_status_counts"]

    info = describe(corr_fed.registry.state.nodes.values())
    ac = next(p for p in info["pairs"] if {p["a"], p["b"]} == {"node-a", "node-c"})
    assert ac["same_operator"] and ac["same_model_family"] and ac["shared_known_ancestors"]
    assert any("node-a/node-c are not independent" in w for w in info["warnings"])


def test_code_tasks_skipped_when_execution_disabled(mock_config, tasks):
    from dataclasses import replace

    cfg = replace(mock_config, allow_code_execution=False)
    report = run_eval(build_federation(cfg, tasks), tasks)
    assert report["skipped_tasks"] == [t.task_id for t in tasks if t.kind == "code"]
    assert report["summary"]["single"]["tasks"] == len(tasks) - len(report["skipped_tasks"])


def test_cli_roundtrip(tmp_path, capsys):
    cfg, bench = str(ROOT / "configs/genesis-mock.toml"), str(ROOT / "benchmarks/phase1-smoke.jsonl")
    state = tmp_path / "state"
    assert main(["run", "--config", cfg, "--tasks", bench, "--task-id", "math-005", "--state-dir", str(state)]) == 0
    assert main(["verify-ledger", "--state-dir", str(state), "--network-id", "dgi-local-mock"]) == 0
    assert "OK:" in capsys.readouterr().out
    assert main(["verify-ledger", "--state-dir", str(state), "--network-id", "wrong-network"]) == 1
    out = tmp_path / "out"
    assert main(["eval", "--config", cfg, "--tasks", bench, "--out", str(out)]) == 0
    assert (out / "report.json").exists() and (out / "report.md").exists()


def test_independence_gate(mock_config, tasks):
    nodes = build_federation(mock_config, tasks).registry.state.nodes
    gate = independence(pair_relationships(nodes["node-a"], nodes["node-c"]))
    assert gate == {"a": "node-a", "b": "node-c", "established": True, "reasons": []}

    corr = build_federation(load_config(ROOT / "configs/correlated-mock.toml"), tasks).registry.state.nodes
    gate = independence(pair_relationships(corr["node-a"], corr["node-c"]))
    assert gate["established"] is False
    assert gate["reasons"] == ["same operator", "same model family",
                               "shared ancestry: alpha-base, mock-alpha-large", "lineage not fully declared"]


def test_shared_hosting_alone_does_not_block_independence(mock_config, tasks):
    """All mock nodes share 'host:local' and the 'mock' provider; that is recorded but is not shared reasoning."""
    nodes = build_federation(mock_config, tasks).registry.state.nodes
    pair = pair_relationships(nodes["node-a"], nodes["node-b"])
    assert pair["shared_infrastructure"] == ["host:local"] and pair["same_provider"]
    assert independence(pair)["established"] is True


def test_agreed_answers_are_counted_apart(mock_config, tasks):
    """'agreed' (ADR 0002 Part B) appears in the status counts, the accepted-by-status table, the
    Markdown report and the experiment's measures."""
    from dgi.eval.experiment import experiment_markdown, run_experiment
    from dgi.providers import ModelProvider

    class Same(ModelProvider):  # every node gives the reference answer; general tasks have no check
        model_id = "same"

        def solve(self, task, *, sample=0):
            return {"answer": task.mock["correct"], "rationale": ""}

        def review(self, task, hypothesis):
            return {"verdict": "accept", "concerns": []}

    general = [t for t in tasks if t.kind == "general"]
    providers = {n: Same() for n in ("node-a", "node-b", "node-c")}
    report = run_eval(build_federation(mock_config, general, providers=providers), general)
    assert report["federation_status_counts"] == {"agreed": len(general)}
    assert report["federation_accepted_by_status"] == {
        "agreed": {"accepted": len(general), "right": len(general), "wrong": 0, "unscored": 0}}
    assert "| agreed | 3 | 3 | 0 | 0 |" in to_markdown(report)

    exp = run_experiment(mock_config, general, seeds=1, configurations=("A",), providers=providers)
    measures = exp["configurations"]["A"]["measures"]
    assert measures["agreed"]["mean"] == len(general) and measures["agreed_wrong"]["mean"] == 0
    assert "Agreed (no check" in experiment_markdown(exp)


def test_wrong_answers_accepted_are_compared_task_by_task():
    # On hard-60's partial-check tasks a plausible wrong answer passes the check (results/partial-easy.md).
    from dgi.tasks import load_tasks

    tasks = [t for t in load_tasks(ROOT / "benchmarks/hard-60.jsonl") if t.kind != "code"]
    report = run_eval(build_federation(load_config(ROOT / "configs/genesis-mock.toml"), tasks), tasks)
    for other in ("verified_best_of_3", "single"):
        c = report["paired_wrong_accepted"][other]
        fed_wrong = report["summary"]["federation"]["wrong_but_accepted"]
        other_wrong = report["summary"][other]["wrong_but_accepted"]
        assert c["only_first_correct"] - c["only_second_correct"] == fed_wrong - other_wrong
    assert report["paired_wrong_accepted"]["single"]["only_second_correct"] > 0
    assert "Only federation accepted a wrong answer" in to_markdown(report)


def test_a_named_synthetic_data_teacher_counts_as_ancestry():
    from types import SimpleNamespace

    from dgi.diversity import independence, pair_relationships

    def rec(node, op, model_id, family, **model):
        return SimpleNamespace(node_id=node, operator_id=op, runtime_provenance_id="r", infrastructure=[],
                               model={"model_id": model_id, "family": family, "provider": "p",
                                      "lineage_status": "declared", "known_ancestors": [f"{family}-base"], **model})

    teacher = rec("t", "op-1", "big-alpha", "alpha")
    student = rec("s", "op-2", "small-beta", "beta", synthetic_data="teachers_named", synthetic_teachers=["alpha"])
    other = rec("o", "op-3", "gamma-7b", "gamma", synthetic_data="teachers_unnamed")
    gate = independence(pair_relationships(teacher, student))
    assert not gate["established"] and gate["reasons"] == ["shared synthetic-data teacher: alpha"]
    # Two students of the same named teacher are not independent either.
    twin = rec("w", "op-4", "small-delta", "delta", synthetic_data="teachers_named", synthetic_teachers=["alpha"])
    assert independence(pair_relationships(student, twin))["reasons"] == ["shared synthetic-data teacher: alpha"]
    # Unnamed teachers are disclosed in the pair, not counted against it.
    pair = pair_relationships(student, other)
    assert pair["synthetic_teachers_unnamed"] == ["o"] and independence(pair)["established"]


def test_configs_without_synthetic_data_keep_their_pair_records():
    from types import SimpleNamespace

    from dgi.diversity import pair_relationships

    r = lambda n, f: SimpleNamespace(node_id=n, operator_id=n, runtime_provenance_id="r", infrastructure=[],
                                     model={"model_id": f, "family": f, "provider": "p", "lineage_status": "declared"})
    assert set(pair_relationships(r("a", "x"), r("b", "y"))) == {
        "a", "b", "same_operator", "same_model_family", "same_provider", "same_runtime", "shared_known_ancestors",
        "lineage_unknown", "shared_infrastructure"}
