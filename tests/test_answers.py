"""Comparing short answers to tasks without a check, by declared type."""

from fractions import Fraction
from pathlib import Path

import pytest

from dgi.eval.metrics import Scorer
from dgi.tasks import Task, load_tasks
from dgi.verification import answers_equivalent
from dgi.verification.answers import canonical, equivalent, validate
from dgi.verification.base import CheckResult
from dgi.workflow import effective_review, synthesize

ROOT = Path(__file__).resolve().parent.parent
NUMBER, YEAR, NAME = ({"type": "none", "answer_type": t} for t in ("number", "year", "name"))
CHOICE = {"type": "none", "answer_type": "choice", "choices": "ABCD"}


@pytest.mark.parametrize("verifier, text, value", [
    (NUMBER, "42", Fraction(42)),
    (NUMBER, "42.", Fraction(42)),  # a final full stop ends the number
    (NUMBER, "about 42 km", Fraction(42)),  # words and units around it are ignored
    (NUMBER, "1,969", Fraction(1969)),  # thousands in groups of three
    (NUMBER, "$1,000,000", Fraction(10**6)),
    (NUMBER, "0.5", Fraction(1, 2)),
    (NUMBER, ".5", Fraction(1, 2)),
    (NUMBER, "1/2", Fraction(1, 2)),
    (NUMBER, "-3/4", Fraction(-3, 4)),
    (NUMBER, "−3", Fraction(-3)),  # Unicode minus
    (NUMBER, "1.5e3", Fraction(1500)),
    (NUMBER, "50%", Fraction(50)),  # the percent sign is ignored: the answer format fixes the unit
    (NUMBER, "1969, in July", Fraction(1969)),
    (YEAR, "1969", 1969),
    (YEAR, "In 1969.", 1969),
    (YEAR, "753 BC", -753),
    (YEAR, "44 BCE", -44),
    (YEAR, "AD 1066", 1066),
    (YEAR, "1066 CE", 1066),
    (CHOICE, "B", "B"),
    (CHOICE, "b", "B"),
    (CHOICE, "(c)", "C"),
    (CHOICE, "D)", "D"),
    (CHOICE, "A.", "A"),
    (CHOICE, "Option C", "C"),
    (CHOICE, "answer: d", "D"),
    (NAME, "The Eiffel Tower", "eiffel tower"),
    (NAME, "eiffel tower.", "eiffel tower"),
    (NAME, "Zürich", "zurich"),
    (NAME, "Jean-Paul Sartre", "jean paul sartre"),
])
def test_answers_are_read_as_their_type(verifier, text, value):
    assert canonical(verifier, text) == value


@pytest.mark.parametrize("verifier, text", [
    (NUMBER, "3 or 4"),  # two numbers: which one?
    (NUMBER, "1,5"),  # not a thousands separator, and not read as a decimal comma
    (NUMBER, "1.2.3"),
    (NUMBER, "1960s"),
    (NUMBER, "x2"),
    (NUMBER, "1/0"),
    (NUMBER, "I am not sure"),
    (NUMBER, ""),
    (NUMBER, None),
    (NUMBER, "9" * 300),  # too long to read
    (YEAR, "1969.5"),
    (YEAR, "the 1960s"),
    (YEAR, "0"),
    (YEAR, "AD 5 BC"),
    (CHOICE, "E"),  # outside the declared choices
    (CHOICE, "A or B"),
    (CHOICE, "AB"),
    (NAME, "!!!"),
])
def test_answers_that_cannot_be_read_as_their_type(verifier, text):
    assert canonical(verifier, text) is None


@pytest.mark.parametrize("verifier, a, b, expected", [
    (NUMBER, "0.5", "1/2", True),
    (NUMBER, "1,000", "1000.", True),
    (NUMBER, "42", "43", False),
    (NUMBER, "42", "forty-two", None),  # cannot be read: unknown, never agreement
    (YEAR, "1969", "In 1969.", True),
    (YEAR, "753 BC", "753", False),
    (CHOICE, "B", "(b)", True),
    (CHOICE, "B", "C", False),
    (NAME, "The Eiffel Tower", "Eiffel tower", True),
    (NAME, "Mercury", "planet Mercury", False),  # no guessing beyond the stated normalisation
])
def test_equivalence_by_type(verifier, a, b, expected):
    assert equivalent(verifier, a, b) is expected


@pytest.mark.parametrize("verifier, message", [
    ({"type": "none", "answer_type": "date"}, "unknown answer_type"),
    ({"type": "sympy_roots", "answer_type": "number"}, "only to tasks without an objective check"),
    ({"type": "none", "answer_type": "number", "choices": "ABCD"}, "only to answer_type 'choice'"),
    ({"type": "none", "answer_type": "choice", "choices": "AAB"}, "distinct letters"),
    ({"type": "none", "answer_type": "choice", "choices": "A1"}, "distinct letters"),
])
def test_bad_declarations_are_refused(verifier, message):
    with pytest.raises(ValueError, match=message):
        validate(verifier)


def _task(verifier, accepted=("1969",), task_id="g-1"):
    return Task.from_dict({"task_id": task_id, "kind": "general", "prompt": "When?", "answer_format": "A year.",
                           "verifier": verifier, "reference": {"accepted_answers": list(accepted)}})


def test_a_reference_answer_must_be_readable_as_the_declared_type():
    with pytest.raises(ValueError, match="task g-1: reference answer 'the sixties' is not a year"):
        _task(YEAR, accepted=("the sixties",))
    with pytest.raises(ValueError, match="task g-1: unknown answer_type"):
        _task({"type": "none", "answer_type": "date"})


@pytest.mark.parametrize("verifier", [YEAR, {"type": "none"}])
@pytest.mark.parametrize("accepted", [None, 0, False, 0.0, "", {}, [], 5, "1969", {"a": 1}, [1969], [None], [[]], ["1969", 1969]])
def test_accepted_answers_in_any_other_form_are_refused(verifier, accepted):
    """They would be passed over when an answer is scored (ADR 0007 §47)."""
    task = {"task_id": "g-1", "kind": "general", "prompt": "When?", "verifier": verifier, "reference": {"answer": "1969"}}
    assert Task.from_dict(task).reference == {"answer": "1969"}  # they can be left out
    with pytest.raises(ValueError, match="task g-1: accepted_answers is a list of texts, and not empty"):
        Task.from_dict({**task, "reference": {"answer": "1969", "accepted_answers": accepted}})


def test_a_reference_answer_that_is_not_text_is_refused_as_a_value_error():
    with pytest.raises(ValueError, match="task g-1: reference answer 1969 is not a year"):
        Task.from_dict({"task_id": "g-1", "kind": "general", "prompt": "When?", "verifier": YEAR, "reference": {"answer": 1969}})


def test_untyped_tasks_keep_the_phase1_comparison(task_map):
    """Every benchmark made before answer types declares none, so its records cannot change."""
    general = task_map["general-001"]
    assert "answer_type" not in general.verifier
    assert answers_equivalent(general, "Venus", "venus.") is True
    assert answers_equivalent(general, "1969", "In 1969") is False  # text, not values
    for path in sorted((ROOT / "benchmarks").glob("*.jsonl")):
        if not path.name.startswith("nocheck-"):  # the benchmarks written for typed answers
            assert not any("answer_type" in t.verifier for t in load_tasks(path)), path.name


def test_the_workflow_and_the_scorer_use_the_declared_type():
    task = _task(YEAR)
    assert answers_equivalent(task, "1969", "In 1969.") is True
    assert answers_equivalent(task, "1969", "not sure") is None
    scorer = Scorer(allow_code_execution=False)
    assert scorer.is_correct(task, "In 1969.") is True
    assert scorer.is_correct(task, "1968") is False
    assert scorer.is_correct(task, "not sure") is False  # an unreadable answer is not right
    # The self-contradiction rule compares with the same rule.
    out = effective_review(task, {"verdict": "reject", "own_answer": "1969."}, "In 1969")
    assert out["verdict"] == "unclear" and out["rule"] == "self_contradiction"


INDEPENDENT = {"a": "node-a", "b": "node-c", "established": True, "reasons": []}
NO_CHECK = CheckResult("not_applicable", "none", "no objective verification method for this task")


@pytest.mark.parametrize("hyp, der, status, accepted", [
    ("1969", "In 1969.", "agreed", "1969"),  # the same year written two ways: now agreement
    ("1969", "1968", "disputed", None),
    ("1969", "the sixties", "inconclusive", None),  # cannot be read: agreement unknown
])
def test_synthesis_with_a_typed_task(hyp, der, status, accepted):
    record = synthesize(_task(YEAR), hypothesis={"answer": hyp}, derivation={"answer": der},
                        review={"verdict": "accept"}, hyp_check=NO_CHECK, der_check=NO_CHECK,
                        diversity_info={"pairs": [], "warnings": []}, derivation_independence=INDEPENDENT,
                        expected_models={})
    assert record["status"] == status and record["accepted_answer"] == accepted
