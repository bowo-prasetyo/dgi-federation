"""What a node signed is read in one way everywhere: as the state machine reads it (ADR 0007 §47, §48.5).

A node may sign any bytes. The ledger takes a text without a JSON object, or with an answer that is no text, as giving no
answer. A report that read it otherwise found a difference where there was none, or stopped. A reviewer that couldn't read it
looked silent.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from test_messages import make  # noqa: F401
from test_sealed_answers import _commit, _reveal, _score_all, fed, tasks  # noqa: F401
from test_settlement import Flow, cfg, code_task, number_task  # noqa: F401

from dgi import calibration, node
from dgi.canonical import canonical_bytes, content_hash
from dgi.operations import shown_to_reviewer
from dgi.providers.base import review_prompt
from dgi.workflow import reproduce_checks

ROOT = Path(__file__).resolve().parent.parent
# Each is taken as no answer.
ODD = {"half a pair": '{"answer":"x = 1 # \\ud800"}', "a number": '{"answer":5}', "a list": '{"answer":["5"]}', "no answer": "{}",
       "no object": "[1]", "no JSON": "x = 1", "nothing": "", "too deep": "[" * 100 + "]" * 100}


@pytest.fixture
def signs(monkeypatch):
    """From here on, every solver signs this text instead of its own."""
    def made(data: bytes) -> None:
        monkeypatch.setattr(node, "canonical_bytes", lambda v: data if isinstance(v, dict) and "rationale" in v else canonical_bytes(v))
    return made


@pytest.mark.parametrize("text", ODD.values(), ids=ODD)
@pytest.mark.parametrize("task", [code_task, number_task])
def test_checks_run_again_find_what_the_ledger_says_whatever_was_signed(cfg, signs, task, text):  # noqa: F811
    flow = Flow(cfg, task())
    signs(text.encode())
    flow.contribute().reveal()
    flow.submit()
    assert {o["result"]["detail"] for o in flow.cr["outcomes"].values()} == {"no answer produced"}
    for run in (False, True):
        assert reproduce_checks(flow.reg, {flow.task.task_id: flow.task}, allow_code_execution=run) == {"workflows": 1, "mismatches": []}


@pytest.mark.parametrize("text", ODD.values(), ids=ODD)
def test_the_report_on_sealed_answers_reads_them_as_they_were_scored(fed, tasks, signs, text):  # noqa: F811
    tasks = tasks[:2]
    secret, key = _commit(fed, tasks)
    results = [fed.workflow.run(tasks[0])]  # the audit asks for an answer that was scored, too
    signs(text.encode())
    results.append(fed.workflow.run(tasks[1]))
    _reveal(fed.registry, secret, key)
    _score_all(fed, results)
    result = calibration.audit(fed.registry, fed.store, tasks, "cal-1")
    assert result["passed"] and result["totals"]["unscored_no_answer"] == 2, result
    assert result["totals"]["scored"] == 2 and result["totals"]["answers_scored"] == 2


@pytest.mark.parametrize("data", [*(t.encode() for t in ODD.values()), b"\xff\xfe"], ids=[*ODD, "no UTF-8"])
def test_a_reviewer_has_something_to_review_whatever_the_solver_signed(make, signs, data):  # noqa: F811
    """Through the gateways, as on a network: the node that couldn't read it gave its role up, and its record had a role
    without an answer. So did each that took its place."""
    w = make()
    signs(data)
    reviewer, wf = w.role_holder("review"), w.registry.workflow(w.wid)
    for role in ("hypothesis", "derivation", "review"):
        assert w.leave(w.envelope(role)) == "accepted"
        w.pause(0)
    assert w.registry.state.checkpoints[f"{w.wid}.cp1"]["artifact"]["content_hash"] == content_hash(data)
    assert "review" in wf.contributed and wf.withdrawals == [] and w.said == []
    assert w.registry.state.records["liveness"][reviewer]["no_answer"] == 0


def test_an_ordinary_hypothesis_is_shown_as_before():
    said = {"task_id": "t", "answer": "5", "rationale": "2 + 3", "served_model": "m", "error": None, "blind": "b"}
    shown = shown_to_reviewer(canonical_bytes(said))
    assert shown == {"answer": "5", "rationale": "2 + 3"}
    assert review_prompt(number_task(), shown) == review_prompt(number_task(), said)
    assert shown_to_reviewer(b'{"answer":"5","rationale":"\\ud800"}') == {"answer": "5", "rationale": ""}
    assert shown_to_reviewer(json.dumps({"answer": "5", "rationale": ["x"]}).encode()) == {"answer": "5", "rationale": ""}


READS = re.compile(r"(?:json\.loads|parse_json)\([^\n]*(?:content|answer|artifact|\[\"text\"\]|store\.get\()")


def test_only_read_contribution_reads_a_contribution():
    """Each of the four that did it otherwise is found by this, and there may be others that are written differently."""
    found = {f"{p.relative_to(ROOT)}: {line.strip()}" for p in (ROOT / "src").rglob("*.py")
             for line in p.read_text(encoding="utf-8").splitlines() if READS.search(line)}
    assert found == set()
    for line in ('answer = json.loads(first["contents"][role]).get("answer")',
                 'answer = json.loads(store.get(first["inputs"][role]["content_hash"])).get("answer")',
                 'hyp_content = parse_json(store.get(hypothesis.content_hash).decode("utf-8"))',
                 'said = parse_json(wf.checks["answers"][role]["text"])'):
        assert READS.search(line)
