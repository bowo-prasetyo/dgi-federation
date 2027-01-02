"""Comparing short answers to tasks without an objective check, by declared type.

A task with ``verifier.type = "none"`` has no check, so the only signal is
whether two answers agree (ADR 0002 Part B). Comparing raw text undercounts
agreement: "1969", "1969." and "In 1969" are the same answer. A task can
declare ``verifier.answer_type`` to say what kind of answer it asks for, and
answers are then compared as that kind:

- ``number``: exactly one number in the answer; integers, decimals, simple
  fractions (``3/4``), scientific notation with an exponent of at most
  ``MAX_EXPONENT`` either way, and thousands separated by commas
  in groups of three. Compared as exact values, so ``0.5`` equals ``1/2``.
  Words, units and a percent sign around it are ignored, so the task's answer
  format must fix the unit.
- ``year``: a ``number`` that is an integer, optionally followed by ``BC`` or
  ``BCE`` (a negative year) or preceded or followed by ``AD`` or ``CE``.
- ``choice``: one letter, as ``B``, ``b``, ``(B)``, ``B)``, ``B.`` or
  ``Option B``. With ``verifier.choices`` (such as ``"ABCD"``) a letter
  outside it does not count.
- ``name``: text compared after Unicode normalisation, removing accents,
  case, punctuation and a leading article (the, a, an).

An answer that cannot be read as its type ("I am not sure", two numbers, two
letters) cannot be compared: :func:`equivalent` returns ``None``, which
synthesis records as agreement unknown, never as agreement. The comparison
never looks at the task's reference answer.

Tasks that declare no ``answer_type`` keep the comparison Phase 1 has always
used (lowercased text with surrounding space and a final full stop removed);
that comparison stays in :mod:`dgi.verification`, and this module is not used
for them.
"""

from __future__ import annotations

import re
import unicodedata
from fractions import Fraction
from typing import Any

ANSWER_TYPES = ("number", "year", "choice", "name")
MAX_LEN = 200
MAX_EXPONENT = 1000  # of a number in scientific notation: its exact value is worked out (ADR 0007 §47)

# One number: a sign, then thousands in groups of three or plain digits, then decimals, an exponent,
# or a denominator. Digits that touch letters ("x2", "1960s") are not a number, and neither are digits
# joined by a comma or full stop that is not a thousands separator or a decimal point ("1,5", "1.2.3").
# A full stop or comma after the number ends it ("1969.", "1969, in July").
_NUMBER = re.compile(
    r"(?<![\w.,/])"
    r"(?P<sign>[-+])?"
    r"(?P<int>\d{1,3}(?:,\d{3})+|\d+)?"
    r"(?:(?P<dec>\.\d+)|(?P<den>/\d+))?"
    r"(?P<exp>[eE][-+]?\d+)?"
    r"(?![\w/]|[.,]\d)"
)
_ERA = re.compile(r"^\s*(?:(?P<pre>ad|ce)\s+)?(?P<rest>.*?)(?:\s+(?P<post>bc|bce|ad|ce))?\s*$", re.IGNORECASE)
_CHOICE = re.compile(r"^(?:(?:option|answer|choice)\s*:?\s*)?\(?(?P<letter>[a-z])\)?[.:]?$", re.IGNORECASE)
_ARTICLE = re.compile(r"^(?:the|a|an)\s+")


def validate(verifier: dict[str, Any]) -> None:
    """Raise ValueError if a ``none`` verifier declares an answer type it cannot use."""
    answer_type = verifier.get("answer_type")
    if answer_type is None:
        return
    if verifier.get("type", "none") != "none":
        raise ValueError("answer_type applies only to tasks without an objective check (verifier type 'none')")
    if answer_type not in ANSWER_TYPES:
        raise ValueError(f"unknown answer_type {answer_type!r}; expected one of {ANSWER_TYPES}")
    choices = verifier.get("choices")
    if choices is not None:
        if answer_type != "choice":
            raise ValueError("choices applies only to answer_type 'choice'")
        if not (isinstance(choices, str) and choices.isalpha() and len(set(choices.upper())) == len(choices)):
            raise ValueError(f"choices must be distinct letters, such as 'ABCD'; got {choices!r}")


def canonical(verifier: dict[str, Any], text: str | None) -> Any:
    """The answer as a comparable value of the task's type, or None if it cannot be read as one."""
    if text is None or len(text) > MAX_LEN:
        return None
    text = unicodedata.normalize("NFKC", str(text)).replace("−", "-").strip()
    if not text:
        return None
    answer_type = verifier.get("answer_type")
    if answer_type == "number":
        return _number(text)
    if answer_type == "year":
        return _year(text)
    if answer_type == "choice":
        return _choice(text, verifier.get("choices"))
    if answer_type == "name":
        return _name(text)
    raise ValueError(f"unknown answer_type {answer_type!r}")


def equivalent(verifier: dict[str, Any], a: str | None, b: str | None) -> bool | None:
    """Whether two answers agree as the task's type; None when either cannot be read as it."""
    ca, cb = canonical(verifier, a), canonical(verifier, b)
    if ca is None or cb is None:
        return None
    return ca == cb


def _number(text: str) -> Fraction | None:
    found = [m for m in _NUMBER.finditer(text) if m.group("int") or m.group("dec")]
    if len(found) != 1:
        return None
    m = found[0]
    digits = (m.group("int") or "0").replace(",", "")
    if m.group("exp") and abs(int(m.group("exp")[1:])) > MAX_EXPONENT:
        return None  # ``1e100000000`` would take every validator for ever (ADR 0007 §47)
    try:
        if m.group("den"):
            den = int(m.group("den")[1:])
            if den == 0 or m.group("exp"):
                return None
            value = Fraction(int(digits), den)
        else:
            value = Fraction(digits + (m.group("dec") or "") + (m.group("exp") or ""))
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    return -value if m.group("sign") == "-" else value


def _year(text: str) -> int | None:
    m = _ERA.match(text)
    if m is None:
        return None
    if m.group("pre") and m.group("post"):
        return None
    value = _number(m.group("rest"))
    if value is None or value.denominator != 1 or value == 0:
        return None
    year = int(value)
    if (m.group("post") or "").lower() in ("bc", "bce"):
        return None if year < 0 else -year
    return year


def _choice(text: str, choices: str | None) -> str | None:
    m = _CHOICE.match(text)
    if m is None:
        return None
    letter = m.group("letter").upper()
    if choices is not None and letter not in choices.upper():
        return None
    return letter


def _name(text: str) -> str | None:
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    words = re.sub(r"[^\w\s]", " ", stripped.lower()).split()
    name = _ARTICLE.sub("", " ".join(words))
    return name or None
