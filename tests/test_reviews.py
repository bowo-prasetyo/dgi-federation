"""Review prompt v2, carrying answers into a reviews-only recording, and scoring every review."""

from pathlib import Path

import pytest

from dgi.cli import main
from dgi.config import load_config
from dgi.eval.reviews import render_review_audit, review_audit
from dgi.providers import ModelProvider
from dgi.providers.base import REVIEW_SYSTEM, normalize_review, parse_reply
from dgi.replay import CacheMismatch, carry_answers, record
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def pool_config():
    return load_config(ROOT / "configs" / "pool-mock.toml")


@pytest.fixture(scope="module")
def math_tasks():
    return load_tasks(ROOT / "benchmarks" / "math-60.jsonl")[:6]


class Prompted(ModelProvider):
    """Answers right on every other task (001, 005, 009, ...), wrong otherwise; the review depends on ``style``."""

    def __init__(self, model_id, *, solve_system="solve v1", review_system="review v1", style="reject"):
        self.model_id, self.solve_system, self.review_system, self.style = model_id, solve_system, review_system, style
        self.calls = {"solve": 0, "review": 0}

    def describe(self):
        return {"prompts": {"template_version": self.review_system, "solve_system": self.solve_system,
                            "review_system": self.review_system,
                            "templates": {"solve_prompt": "s", "review_prompt": self.review_system}},
                "inference": {"model_id": self.model_id}}

    def solve(self, task, *, sample=0):
        self.calls["solve"] += 1
        right = int(task.task_id.rsplit("-", 1)[1]) % 4 == 1  # 001, 005, 009
        return {"answer": task.reference["answer"] if right else "12345", "rationale": "r"}

    def review(self, task, hypothesis):
        self.calls["review"] += 1
        if self.style == "reject":
            return {"verdict": "reject", "concerns": ["lacks justification"]}
        if self.style == "contradict":  # works the task out right, then rejects whatever it is shown
            return {"verdict": "reject", "concerns": ["lacks justification"], "own_answer": task.reference["answer"]}
        right = hypothesis["answer"] == task.reference["answer"]
        return {"verdict": "accept" if right else "reject", "concerns": [] if right else ["wrong value"],
                "own_answer": task.reference["answer"]}


def _providers(cfg, **kw):
    return {n.spec.node_id: Prompted(n.spec.model.model_id, **kw) for n in cfg.nodes}


def test_review_prompt_asks_for_an_own_answer_and_a_named_error():
    assert '"own_answer"' in REVIEW_SYSTEM and "Accept only if you could not find a problem" not in REVIEW_SYSTEM
    assert "not the explanation" in REVIEW_SYSTEM and '"unclear" if you cannot tell' in REVIEW_SYSTEM
    reply = parse_reply("review", '{"own_answer": "x**2/2", "verdict": "accept", "concerns": []}', "m")
    assert reply == {"verdict": "accept", "concerns": [], "own_answer": "x**2/2", "served_model": "m"}
    assert normalize_review({"verdict": "reject", "concerns": "bad"})["own_answer"] == ""  # v1 replies still parse
    assert normalize_review({"verdict": "accept", "own_answer": ["1", "2"]})["own_answer"] == '["1", "2"]'


def test_answers_are_carried_and_only_reviews_are_asked(pool_config, math_tasks, tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    record(pool_config, math_tasks, old, providers=_providers(pool_config))
    live = _providers(pool_config, review_system="review v2", style="fair")
    carried = carry_answers(pool_config, old, new, providers=live)
    assert carried[pool_config.baseline_node_id()] == 3 * len(math_tasks)  # the baseline samples too
    stats = record(pool_config, math_tasks, new, providers=live)
    assert stats["complete"] and sum(p.calls["solve"] for p in live.values()) == 0
    assert sum(p.calls["review"] for p in live.values()) == sum(stats["live_calls"].values()) > 0

    before = review_audit(pool_config, math_tasks, old)["totals"]
    after = review_audit(pool_config, math_tasks, new)["totals"]
    assert before["right_rejected_share"] == 1.0 and before["discrimination"] == 0.0
    assert after["right_rejected_share"] == 0.0 and after["discrimination"] == 1.0
    assert sum(before["right_answers"].values()) == sum(after["right_answers"].values())  # the same answers


def test_answers_from_another_solve_setup_are_refused(pool_config, math_tasks, tmp_path):
    old = tmp_path / "old"
    record(pool_config, math_tasks, old, providers=_providers(pool_config))
    with pytest.raises(CacheMismatch, match="solve prompt"):
        carry_answers(pool_config, old, tmp_path / "new", providers=_providers(pool_config, solve_system="solve v2"))
    assert not (tmp_path / "new").exists() or not list((tmp_path / "new").iterdir())  # nothing half-written
    with pytest.raises(ValueError, match="new directory"):
        carry_answers(pool_config, old, old, providers=_providers(pool_config))


def test_audit_counts_own_answers_and_renders(pool_config, math_tasks, tmp_path):
    record(pool_config, math_tasks, tmp_path, providers=_providers(pool_config, style="fair"))
    audit = review_audit(pool_config, math_tasks, tmp_path)
    r = audit["reviewers"]["node-a"]
    assert r["own_answer_given"] == r["own_answer_right"] > 0
    assert r["rejected_right_answer_with_own_answer_right"] == 0
    md = render_review_audit(audit)
    assert "| node-a |" in md and "Discrimination" in md and "+100.0" in md


def test_cli_record_with_answers_from_resumes(tmp_path, capsys):
    config, tasks = str(ROOT / "configs" / "pool-mock.toml"), str(ROOT / "benchmarks" / "math-60.jsonl")
    old, new = str(tmp_path / "old"), str(tmp_path / "new")
    assert main(["record", "--config", config, "--tasks", tasks, "--cache", old]) == 0
    capsys.readouterr()
    for expected in ("carried", "resuming"):
        assert main(["record", "--config", config, "--tasks", tasks, "--cache", new, "--answers-from", old]) == 0
        assert expected in capsys.readouterr().err
    assert main(["reviews", "--config", config, "--tasks", tasks, "--cache", new, "--out", str(tmp_path / "rv")]) == 0
    assert (tmp_path / "rv" / "reviews.md").exists() and "Discrimination" in capsys.readouterr().out


def test_audit_scores_the_reviews_again_with_the_self_contradiction_rule(pool_config, math_tasks, tmp_path):
    record(pool_config, math_tasks, tmp_path, providers=_providers(pool_config, style="contradict"))
    audit = review_audit(pool_config, math_tasks, tmp_path)
    raw, ruled = audit["totals"], audit["with_rule"]["totals"]
    assert raw["right_rejected_share"] == 1.0 and raw["wrong_caught_share"] == 1.0
    # Every rejection of a right answer contradicted the reviewer's own (right) answer; no wrong one did.
    assert ruled["right_rejected_share"] == 0.0 and ruled["wrong_caught_share"] == 1.0
    assert ruled["right_answers"]["unclear"] == raw["right_answers"]["reject"] > 0
    changed = [r["changed_by_rule"] for r in audit["with_rule"]["reviewers"].values()]
    assert sum(c["right"] for c in changed) == raw["right_answers"]["reject"] and sum(c["wrong"] for c in changed) == 0
    md = render_review_audit(audit)
    assert "## With the self-contradiction rule" in md
    assert f"It changed {raw['right_answers']['reject']} rejections of right answers and 0 of wrong ones." in md
