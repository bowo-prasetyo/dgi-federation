"""What others write neither stops a node because UTF-8 can't hold it, nor fills its state for nothing (ADR 0007 §48).

That no operation takes a large text anywhere is checked for each operation that any test applies (``malformed.check_bounded``).
Here are the cases that this can't reach, and the limits themselves.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace

import pytest
from test_settlement import OPEN, Flow, cfg, code_task, number_task  # noqa: F401

from dgi.canonical import canonical_bytes, content_hash
from dgi.keys import KeyPair
from dgi.operations import (
    build_checker_registration,
    build_missed_synthesis,
    build_publish_answer,
    build_registration,
    build_workflow_registration,
    expiring_workflow_id,
    latest_register_by,
    read_contribution,
)
from dgi.registry import MAX_DESCRIPTIVE_BYTES, RegistryError
from dgi.rules import MAX_ENVIRONMENT_BYTES, MAX_WORKFLOW_TYPE

HALF = "\ud800"


# -- a text that UTF-8 can't hold -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("half", ["\\ud800", "\\udfff", "\\ude00\\ud83d"])
def test_a_text_with_half_a_pair_counts_as_not_given(half):
    said = read_contribution(f'{{"answer":"x{half}","error":"{half}","own_answer":"{half}","served_model":"{half}",'
                             f'"verdict":"{half}","concerns":["a","{half}","b"]}}')
    assert said == {"answer": None, "error": None, "own_answer": None, "served_model": None, "verdict": "unclear",
                    "concerns": ["a", "b"]}


def test_a_whole_pair_is_read_as_the_character_it_is():
    assert read_contribution('{"answer":"\\ud83d\\ude00","concerns":["\\ud83d\\ude00"]}')["answer"] == "\U0001f600"
    assert read_contribution('{"concerns":["\\ud83d\\ude00"]}')["concerns"] == ["\U0001f600"]


def test_an_answer_that_utf_8_cannot_hold_stops_no_node(cfg):  # noqa: F811
    """A node signed it, two checkers let it pass, and the synthesis was missed. The answer then went into the state as text,
    and no node could work out the block's app hash."""
    flow = Flow(cfg, code_task(), attest=False, checker_operators=OPEN, synthesis_deadline=4).contribute()
    text = json.dumps({"answer": f"x = 1  # {HALF}"})
    for role, kept in flow.cr["answer_roles"].items():
        kept["content_hash"] = content_hash(text.encode())  # as if the node had signed this
        flow.reg.publish_answer(build_publish_answer(flow.net, workflow_id=flow.wid, role=role, text=text))
    assert flow.reg.orderer.execute(flow.reveal_operation()).code == 0
    # What gives no answer fails its check, and no checker is asked.
    assert flow.cr["attest_roles"] == [] and {o["result"]["outcome"] for o in flow.cr["outcomes"].values()} == {"failed"}
    flow.until(flow.cr["synthesis_deadline"])
    flow.reg.record_missed_synthesis(build_missed_synthesis(flow.net, workflow_id=flow.wid))
    assert flow.cr["missed_synthesis"]["status"] == "refuted" and HALF not in repr(flow.wf)
    flow.reg.advance(2)


# -- one synthesis ----------------------------------------------------------------------------------------------------------

def synthesized(cfg):  # noqa: F811
    flow = Flow(cfg, number_task()).contribute().reveal()
    flow.submit()
    return flow, copy.deepcopy(flow.wf.syntheses[0])


def test_a_workflow_has_one_synthesis_whatever_the_next_one_names(cfg):  # noqa: F811
    flow, first = synthesized(cfg)
    flow.reg.advance(3)
    for n in range(3):
        again = {**first, "checker_environment": {**first["checker_environment"], "note": str(n)}}
        assert "already recorded" in flow.reg.submit("recordSynthesis", again).log
        assert flow.reg.submit_synthesis(again) is None  # for a member, the result it has is the one that is there
    assert flow.wf.syntheses == [first]
    other = copy.deepcopy(first)
    other["record"]["status"] = "refuted"
    with pytest.raises(RegistryError, match="already recorded"):
        flow.reg.submit_synthesis(other)


def test_a_member_whose_synthesis_comes_second_is_told_that_it_is_there(cfg, monkeypatch):  # noqa: F811
    """Somebody else's is recorded between the look at the state and the block."""
    flow = Flow(cfg, number_task()).contribute().reveal()
    real = flow.reg._append

    def after_another(operation, payload):
        real(operation, {**payload, "checker_environment": {**payload["checker_environment"], "software_hash": "another"}})
        return real(operation, payload)

    monkeypatch.setattr(flow.reg, "_append", after_another)
    assert flow.submit() is None and flow.wf.syntheses[0]["checker_environment"]["software_hash"] == "another"


def test_a_synthesis_says_nothing_that_nobody_reads(cfg):  # noqa: F811
    flow = Flow(cfg, number_task()).contribute().reveal()
    sent = []
    flow.reg._append, real = lambda _, payload: sent.append(payload), flow.reg._append
    flow.submit()
    good, flow.reg._append = sent[0], real
    for change, why in (
            (lambda p: p.update(method_reference="another"), "method_reference"),
            (lambda p: p["inputs"]["review"].update(note="x"), "exactly checkpoint_id and content_hash"),
            (lambda p: p["inputs"]["review"].pop("content_hash"), "exactly checkpoint_id and content_hash"),
            (lambda p: p["checker_environment"].update(note="x" * MAX_ENVIRONMENT_BYTES), "longer than 4096 bytes")):
        bad = copy.deepcopy(good)
        change(bad)
        with pytest.raises(RegistryError, match=why):
            flow.reg.submit_synthesis(bad)
    full = filled(copy.deepcopy(good["checker_environment"]), MAX_ENVIRONMENT_BYTES)
    assert flow.reg.submit("recordSynthesis", {**good, "checker_environment": full}).code == 0


# -- the limits -------------------------------------------------------------------------------------------------------------

def filled(obj, size):
    """``obj`` with a ``note`` that makes it exactly ``size`` bytes long."""
    obj["note"] = ""
    obj["note"] = "x" * (size - len(canonical_bytes(obj)))
    assert len(canonical_bytes(obj)) == size
    return obj


def registration(flow, **change):
    wid = expiring_workflow_id("wf-of-another", latest_register_by(flow.reg))
    return build_workflow_registration(flow.net, **{
        "workflow_id": wid, "workflow_type": "x", "task_id": "t", "task_hash": "sha256:" + "0" * 64, "requirements": flow.req,
        "seed_delay": 1, "requester_id": "somebody", "requester_key": KeyPair.generate(), **change})


def test_a_registration_of_a_stranger_is_short(cfg):  # noqa: F811
    flow = Flow(cfg, number_task())
    for bad, why in ((registration(flow, workflow_type="é" * (MAX_WORKFLOW_TYPE + 1)), "at most 128 characters"),
                     (registration(flow, comparison={"type": "none", "choices": ["x" * 100] * 100}), "longer than 8192 bytes"),
                     ({**registration(flow), "operation": "x"}, "malformed")):
        result = flow.reg.submit("registerWorkflow", bad)
        assert result.code == 1 and why in result.log
    assert flow.reg.submit("registerWorkflow", registration(flow, workflow_type="é" * MAX_WORKFLOW_TYPE)).applied


def test_a_node_says_what_it_is_in_few_words(cfg):  # noqa: F811
    """The hash of its model is the registration's own, so the copies with a large text never reach this."""
    flow = Flow(cfg, number_task())
    key, node_key = KeyPair.generate(), KeyPair.generate()
    spec = replace(cfg.nodes[0].spec, node_id="node-new", operator_id="operator-new")

    def sent(ancestor):
        return build_registration(flow.net, replace(spec, model=replace(spec.model, known_ancestors=(ancestor,))), key, node_key)

    room = MAX_DESCRIPTIVE_BYTES - len(canonical_bytes(sent("")))
    over = flow.reg.submit("registerNode", sent("x" * (room + 1)))
    assert over.code == 1 and "longer than 8192 bytes" in over.log
    assert flow.reg.submit("registerNode", sent("x" * room)).applied


def test_a_checker_names_its_environment_and_nothing_else(cfg):  # noqa: F811
    flow = Flow(cfg, number_task(), checker_operators=OPEN)
    env = {"software_hash": "x", "dependencies": {}}

    def sent(environment):
        return build_checker_registration(flow.net, checker_id="chk", checker_key=KeyPair.generate(), operator_id="chk-op",
                                          operator_key=KeyPair.generate(), environment=environment)

    over = flow.reg.submit("registerChecker", sent(filled(dict(env), MAX_ENVIRONMENT_BYTES + 1)))
    assert over.code == 1 and "longer than 4096 bytes" in over.log
    assert flow.reg.submit("registerChecker", sent(filled(dict(env), MAX_ENVIRONMENT_BYTES))).applied
