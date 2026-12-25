"""A key or a signature has one text (ADR 0007 §39).

Python's base64url decoder also takes other spellings of the same bytes: characters outside the
alphabet, which it skips; ``+`` and ``/`` for ``-`` and ``_``; and a last character whose unused bits
are not zero. Every check that a key is new, or of one kind and not another, compares texts, so the
decoder takes only the text the encoder writes.
"""

from __future__ import annotations

import base64
import re

import pytest

from dgi import schemas
from dgi.consensus import (
    ConsensusParams,
    Genesis,
    GenesisError,
    ReportsError,
    _b64,
    check_checker_operators,
)
from dgi.keys import KeyPair, _unb64, decode_public_key, verify

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
KEY = KeyPair.from_seed(bytes(range(32)))
BODY = {"a": 1}


def spellings(text: str) -> dict[str, str]:
    """Other texts that Python's decoder takes for the same bytes as ``text``."""
    last = ALPHABET.index(text[-1])
    unused = {43: 3, 86: 15}[len(text)]  # the unused low bits of the last character
    out = {"the last character with an unused bit set": text[:-1] + ALPHABET[last | 1 if unused else last],
           "four dots inside": text[:8] + "...." + text[8:],
           "four spaces inside": text[:8] + "    " + text[8:],
           "padding": text + "=" * (-len(text) % 4) + "====",
           "a newline at the end": text + "\n"}
    if "-" in text or "_" in text:
        out["+ and / for - and _"] = text.replace("-", "+").replace("_", "/")
    assert all(s != text for s in out.values())
    return out


def _lenient(text: str) -> bytes:  # the decoder before §39
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def test_python_takes_each_other_spelling_of_a_key_for_the_same_bytes_and_the_decoder_takes_none():
    text = KEY.public.removeprefix("ed25519:")
    raw = _unb64(text)
    assert len(raw) == 32
    taken = []
    for how, other in spellings(text).items():
        try:
            if _lenient(other) == raw:
                taken.append(how)
        except ValueError:
            pass  # not taken even before §39
        with pytest.raises(ValueError, match="canonical"):
            _unb64(other)
    assert {"the last character with an unused bit set", "four dots inside", "four spaces inside"} <= set(taken)


def test_a_key_or_a_signature_spelled_otherwise_does_not_verify():
    sig = KEY.sign("net", "p", BODY)
    assert verify(KEY.public, "net", "p", BODY, sig)
    for how, other in spellings(KEY.public.removeprefix("ed25519:")).items():
        assert not verify("ed25519:" + other, "net", "p", BODY, sig), how
        with pytest.raises(ValueError):
            decode_public_key("ed25519:" + other)
    for how, other in spellings(sig).items():
        assert not verify(KEY.public, "net", "p", BODY, other), how


def test_honest_keys_and_signatures_are_canonical_and_fit_the_schemas():
    common = schemas.load_schema("operation_common")["$defs"]
    for i in range(200):
        k = KeyPair.from_seed(bytes([i]) * 32)
        sig = k.sign("net", "p", {"i": i})
        assert verify(k.public, "net", "p", {"i": i}, sig)
        assert re.fullmatch(common["public_key"]["pattern"].strip("^$"), k.public)
        assert re.fullmatch(common["signature"]["pattern"].strip("^$"), sig)


def test_the_schemas_refuse_a_key_or_signature_whose_unused_bits_are_set():
    common = schemas.load_schema("operation_common")["$defs"]
    sig = KEY.sign("net", "p", BODY)
    odd_key = spellings(KEY.public.removeprefix("ed25519:"))["the last character with an unused bit set"]
    odd_sig = spellings(sig)["the last character with an unused bit set"]
    assert not re.fullmatch(common["public_key"]["pattern"].strip("^$"), "ed25519:" + odd_key)
    assert not re.fullmatch(common["signature"]["pattern"].strip("^$"), odd_sig)


def test_a_vote_in_the_inclusion_reports_is_canonical_base64():
    good = base64.b64encode(bytes(range(65))).decode()  # 65 bytes: the last character has unused bits
    assert _b64(good, "extension") == bytes(range(65))
    std = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    assert good.endswith("=") and not good.endswith("==")
    odd = good[:-2] + std[std.index(good[-2]) | 1] + "="  # the last data character, before the padding
    assert base64.b64decode(odd, validate=True) == bytes(range(65))
    with pytest.raises(ReportsError, match="canonical"):
        _b64(odd, "extension")


def test_the_genesis_takes_only_canonical_operator_keys():
    other = KeyPair.from_seed(bytes([7]) * 32)
    odd = "ed25519:" + spellings(KEY.public.removeprefix("ed25519:"))["the last character with an unused bit set"]
    check_checker_operators((("c-1", KEY.public), ("c-2", other.public)))
    with pytest.raises(GenesisError, match="canonical"):
        check_checker_operators((("c-1", odd), ("c-2", other.public)))
    with pytest.raises(GenesisError, match="canonical"):
        Genesis("net", (), ConsensusParams(), checker_operators=(("c-1", odd), ("c-2", other.public)))
