"""Answer notation (spec §4.5) and node-level rescue metrics.

The answers below are real model outputs from a 120-task run on math-120
(Qwen3 8B as the hypothesis node, Phi-4-mini as the derivation node). Before
notation was normalised, 13 correct complex-root answers were scored wrong.
"""

from pathlib import Path

import pytest

from dgi.config import build_federation, load_config
from dgi.eval import run_eval, to_markdown
from dgi.eval.harness import _rescue
from dgi.eval.metrics import Scorer
from dgi.tasks import load_tasks
from dgi.verification.math_sympy import UnsafeExpression, normalize_notation, safe_parse

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def bench():
    return {t.task_id: t for t in load_tasks(ROOT / "benchmarks" / "math-120.jsonl")}


@pytest.fixture(scope="module")
def scorer():
    return Scorer(allow_code_execution=False)


# --- correct answers that used to fail for notation --------------------------------

CORRECT = [
    # imaginary unit written as i, √ for square roots (hypothesis node)
    ("roots-002", "[7i, -7i]"),
    ("roots-012", "[1/2 + i*sqrt(43)/2, 1/2 - i*sqrt(43)/2]"),
    ("roots-016", "[-3/2 + sqrt(59)/2*i, -3/2 - sqrt(59)/2*i]"),
    ("roots-020", "[ (3 + i√47)/2, (3 - i√47)/2 ]"),
    ("roots-023", "[2, -2, i, -i]"),
    ("roots-024", "[3, (-3/2 + 3√3/2 i), (-3/2 - 3√3/2 i)]"),
    ("roots-029", "[4, -4, 2i, -2i]"),
    ("roots-030", "[5, -5/2 + (5√3)/2i, -5/2 - (5√3)/2i]"),
    # list items written as strings, LaTeX, lowercase e (derivation node)
    ("roots-004", '["4i", "-4i"]'),
    ("antiderivative-020", r"\frac{1}{2} \arctan(\frac{x}{2}) + C"),
    ("limit-014", "e^3"),
    # other common spellings
    ("roots-011", "{√3, -√3}"),
    ("definite_integral-011", "π/4"),
    ("definite_integral-011", r"$\dfrac{\pi}{4}$"),
    ("expansion-001", "x² − 2·x + 1"),
    ("derivative-017", r"\frac{2}{x^{2} + 4}"),
    ("derivative-016", r"-\frac{(x^2 - x + 9) e^{-x}}{\sqrt{x^2 + 9}}"),
]


@pytest.mark.parametrize("task_id,answer", CORRECT)
def test_correct_answers_pass_whatever_the_notation(bench, scorer, task_id, answer):
    assert scorer.is_correct(bench[task_id], answer) is True


# --- answers that must still fail ---------------------------------------------------

WRONG = [
    ("roots-019", "[1 + 1.7320508075688772, 1 - 1.7320508075688772]"),  # decimal, not the exact sqrt(3)
    ("roots-002", '["5i", "-5i"]'),                                     # readable, but the wrong roots
    ("antiderivative-014", "0.5 * exp(3*x**2)"),
    ("definite_integral-006", "atan(x) + C"),                           # an antiderivative, not a number
    ("definite_integral-014", "x^2*log(x)/2 - x^2/(4*ln(2)) from 1 to 2"),
    ("definite_integral-003", "exp(x) | from x=0 to x=2"),
    ("derivative-017", "1/(2*(1+(x/2)^2)"),                             # unbalanced: not guessed
    ("derivative-018", "(-exp(x)*cos(3*x) + 3*sp.I*sp.sin(3*x)/x)"),    # code, not an answer
    ("derivative-008", r"\frac{d}{dx}[\sin(2x^2 + 4)] = (4x)\cos(2x^2 + 4)"),
    ("definite_integral-012", r"\frac{-1}{3} e^{-x} (x^2 + 2x + 2)\Big|_0^1"),
    ("expansion-001", "(x - 1)^2"),                                     # not expanded
]


@pytest.mark.parametrize("task_id,answer", WRONG)
def test_wrong_or_unfinished_answers_still_fail(bench, scorer, task_id, answer):
    assert scorer.is_correct(bench[task_id], answer) is False


@pytest.mark.parametrize("text,expected", [
    ("[7i, -7i]", "[7i, -7i]"),
    ("i√47", "i*sqrt(47)"),
    ("√(x+1)", "sqrt(x+1)"),
    ('["5i", "-5i"]', "[5i, -5i]"),
    (r"\frac{1}{2}\arctan\left(\frac{x}{2}\right)", "((1)/(2))arctan(((x)/(2)))"),
    ("e^{-x}", "e^(-x)"),
    ("x²", "x**2"),
])
def test_normalisation_is_a_plain_rewrite(text, expected):
    assert normalize_notation(text) == expected


@pytest.mark.parametrize("text", [
    r"\frac{__import__('os')}{1}",
    r"\sqrt{x.__class__}",
    '"open"("/etc/passwd")',
    r"\frac{1}{2",                 # unbalanced
    r"\frac{1}{" * 30 + "x" + "}" * 30,  # nested too deeply
    r"\lim_{x \to 0} x",
    "√" * 300 + "x",
])
def test_rewriting_never_opens_a_way_past_the_allow_lists(text):
    with pytest.raises(UnsafeExpression):
        safe_parse(text)


def test_i_and_e_are_constants():
    import sympy
    assert safe_parse("2i") == 2 * sympy.I and safe_parse("e") == sympy.E


# --- rescue rate ----------------------------------------------------------------------

def test_rescue_rate_counts_only_tasks_the_first_source_got_wrong():
    rows = [{"a": False, "b": True}, {"a": False, "b": False}, {"a": True, "b": False}, {"a": False, "b": None}]
    assert _rescue(rows, "a", "b") == {"first_wrong": 2, "second_right": 1, "rate": 0.5}
    assert _rescue([{"a": True, "b": True}], "a", "b")["rate"] is None


def test_report_rows_carry_node_answers_and_rescue(bench):
    tasks = list(bench.values())[:6]
    fed = build_federation(load_config(ROOT / "configs/genesis-mock.toml"), tasks)
    report = run_eval(fed, tasks)
    row = report["tasks"][0]
    assert set(row["node_answers"]) == {"hypothesis", "derivation", "sample0", "sample1"}
    assert row["node_answers"]["sample0"] == row["answers"]["single"]
    for key in ("derivation_when_hypothesis_wrong", "same_model_sample1_when_sample0_wrong",
                "federation_correct_when_hypothesis_wrong"):
        assert set(report["rescue"][key]) == {"first_wrong", "second_right", "rate"}
    assert "## Second opinion: rescue rate" in to_markdown(report)
