"""JSON from others nests at most ``MAX_NESTING`` levels, counted before it is parsed (ADR 0007 §43).

``json.loads`` raises ``RecursionError``, which is not a ``ValueError``, on JSON nested deeper than
Python's recursion limit; an unexpected error stops a validator (§10.5), so one unsigned operation of a
few kilobytes stopped every validator it reached. The attack on four running validators is in
``tests/test_cometbft_nesting.py``.
"""

from __future__ import annotations

import json
import random
import subprocess
import sys

import pytest
from test_commit_reveal import Run, cfg, tasks  # noqa: F401 (fixtures)

from dgi.canonical import MAX_NESTING, CanonicalizationError, parse_json
from dgi.orderer import (
    Application,
    BlockStore,
    StructureError,
    decode_operation,
    encode_operation,
)
from dgi.registry import CODE_REJECTED, RegistryError
from dgi.snapshot import (
    MAX_SNAPSHOT_NESTING,
    ChunkError,
    Restorer,
    SnapshotError,
    encode_metadata,
    make_snapshot,
    parse_metadata,
)
from dgi.workflow import compute_synthesis

NET = "nesting-net"


def nested(depth: int, inner: str = "") -> str:
    return "[" * depth + inner + "]" * depth


def operation(payload: str) -> str:
    return json.dumps({"network_id": NET, "op_id": "sha256:" + "0" * 64, "operation": "registerNode",
                       "payload": 0}, separators=(",", ":")).replace('"payload":0', f'"payload":{payload}')


def objects(depth: int) -> str:
    return '{"a":' * depth + "0" + "}" * depth


def test_the_limit_is_counted_exactly():
    for text in (nested(MAX_NESTING), objects(MAX_NESTING), "[" + ",".join(["[]"] * 100) + "]"):
        assert parse_json(text) == json.loads(text)
    for text in (nested(MAX_NESTING + 1), objects(MAX_NESTING + 1), "[" * 100_000, nested(100_000),
                 '{"a":' * 100_000, objects(100_000)):
        with pytest.raises(CanonicalizationError, match="nested deeper than 32"):
            parse_json(text)


def test_brackets_in_a_text_are_not_nesting():
    for value in ("[" * 1000, "{" * 1000, '"' + "[" * 1000, "\\" * 7 + "[" * 1000, "\\\"" * 500 + "[" * 99):
        text = json.dumps({"a": [value], value: 1})
        assert parse_json(text) == json.loads(text)


def test_brackets_after_a_text_are_nesting_whatever_the_text_ends_in():
    for value in ('"', "\\", "\\\\", '\\"', "]" * 1000, "}" * 1000, "\n", "\u2028", ""):
        text = f"[{json.dumps(value)},{nested(MAX_NESTING)}]"
        with pytest.raises(CanonicalizationError):
            parse_json(text)


def _depth(value) -> int:
    if isinstance(value, dict | list):
        return 1 + max((_depth(v) for v in (value.values() if isinstance(value, dict) else value)), default=0)
    return 0


def test_the_count_agrees_with_the_parser_on_random_json():
    rng = random.Random(43)

    def value(depth):
        if depth == 0:
            return rng.choice(["[" * 40, '"]', "\\", 1, None, "}{", {}, []])
        inner = value(depth - 1)
        return rng.choice([[rng.choice(["]", '\\"[']), inner], {rng.choice(["[", '"}']): inner}])

    seen = set()
    for _ in range(2000):
        v = value(rng.randint(MAX_NESTING - 3, MAX_NESTING + 2))
        text = json.dumps(v)
        seen.add(_depth(v) <= MAX_NESTING)
        if _depth(v) <= MAX_NESTING:
            assert parse_json(text) == v
        else:
            with pytest.raises(CanonicalizationError):
                parse_json(text)
    assert seen == {True, False}


def test_text_that_is_not_json_is_a_value_error_never_another():
    rng = random.Random(7)
    for _ in range(3000):
        text = "".join(rng.choice('[]{}",:\\a1 \n') for _ in range(rng.randint(0, 200)))
        try:
            parse_json(text)
        except ValueError:
            pass


def test_an_operation_the_size_of_a_block_is_counted_in_linear_time():
    code = ("import time\nfrom dgi.canonical import parse_json\nn = 5_000_000\n"
            "for t in ('\"' + '\\\\' * n, '[' * n, '\"[' * n, '[\"' * n, '[\"\\\\\"' * n, '[]' * n, '\"\\\\' * n):\n"
            "    t = '[' * 33 + ']' * 33 + t\n"
            "    try:\n        parse_json(t)\n    except ValueError:\n        pass\n"
            "    else:\n        raise SystemExit('parsed')\n"
            "for t in ('[' * 33 + '\"' + '\\\\' * n, '\"' + '[' * n, '[]' * n):\n"
            "    try:\n        parse_json(t)\n    except ValueError:\n        pass\n")
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)  # quadratic would be hours


def test_the_limit_holds_where_the_recursion_limit_does_not():
    """A library that raises the recursion limit turns Python's error into a crash of the process on
    3.11; and a caller deep in the stack meets Python's limit sooner. The count depends on neither."""
    code = ("import sys\nsys.setrecursionlimit(10 ** 6)\nfrom dgi.orderer import decode_operation, StructureError\n"
            "try:\n    decode_operation('[' * 500_000 + ']' * 500_000, 'n')\n"
            "except StructureError:\n    print('refused')\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False)
    assert (out.returncode, out.stdout.strip()) == (0, "refused"), out.stderr


@pytest.mark.parametrize("tx", [nested(20_000), "[" * 20_000, operation(nested(20_000)),
                                operation(objects(20_000)), operation(nested(MAX_NESTING))],
                         ids=["lists", "unclosed", "payload", "objects", "one too deep"])
def test_a_deeply_nested_operation_is_malformed_and_never_stops_the_node(tx):
    with pytest.raises(StructureError):
        decode_operation(tx, NET)
    app = Application(NET, BlockStore(None, NET, "application"), None)
    assert app.check_tx(tx).code == CODE_REJECTED
    assert app.role_key(tx) is None
    assert app.check_tx(encode_operation(NET, "registerNode", {})).code == CODE_REJECTED  # still running


def test_an_operation_is_one_level_above_its_payload():
    ok = encode_operation(NET, "registerNode", json.loads(nested(MAX_NESTING - 1)))
    assert decode_operation(ok, NET)["operation"] == "registerNode"
    deep = encode_operation(NET, "registerNode", json.loads(nested(MAX_NESTING)))
    with pytest.raises(StructureError, match="nested deeper"):
        decode_operation(deep, NET)


# -- JSON carried as a text: a node's signed answer -----------------------------------------------


DEEP = '{"answer":' + nested(20_000) + "}"


def _sign_deep_answer(run, role, monkeypatch):
    """The role's holder signs an answer nested deeper than the parser goes, as its own key can."""
    import dgi.node
    with monkeypatch.context() as m:
        m.setattr(dgi.node, "canonical_bytes", lambda content: DEEP.encode())
        run.solve(role)
    assert run.text(role) == DEEP


def test_a_deeply_nested_signed_answer_is_no_answer(cfg, tasks, monkeypatch):  # noqa: F811
    """As any text that is not a JSON object: it is published, and it says nothing (ADR 0007 §47)."""
    run = Run(cfg, tasks)
    run.solve("hypothesis")
    _sign_deep_answer(run, "derivation", monkeypatch)
    run.review()
    run.reveal(["hypothesis", "derivation"])
    run.reg.advance(3)
    assert "derivation" not in run.cr["attest_roles"]
    assert run.cr["outcomes"]["derivation"]["result"]["detail"] == "no answer produced"


def test_deeply_nested_contents_say_nothing(cfg, tasks, monkeypatch):  # noqa: F811
    """The operations that carry signed contents: a synthesis, and the third solver's assignment."""
    run = Run(cfg, tasks, register=False)
    run.task = next(t for t in tasks if t.verifier["type"] == "none")
    run.req = run.fed.workflow.selection.requirements(run.task.kind)
    run.reg.register_workflow(run.registration(commit=False))
    while run.reg.seed_for(run.wid) is None:
        run.reg.append_beacon(run.net)
    run.reg.record_role_assignment(run.reg.prepare_role_assignment(run.wid))
    run.solve("hypothesis")
    _sign_deep_answer(run, "derivation", monkeypatch)
    run.review()
    inputs = {role: {"checkpoint_id": cp, "content_hash": art.content_hash} for role, (art, cp) in run.arts.items()}
    contents = {role: run.text(role) for role in run.arts}
    machine = run.reg.machine
    with pytest.raises(RegistryError, match="does not follow from the signed contents"):
        machine._check_substance(run.wf, {"inputs": inputs, "contents": contents, "record": {}})
    record = compute_synthesis(run.reg, run.fed.store, run.task, run.wid, inputs, allow_code_execution=False)
    assert record["status"] == "inconclusive" and record["derivation_agrees"] is None
    machine._check_substance(run.wf, {"inputs": inputs, "contents": contents, "record": record})  # so the work can end


def test_the_rules_parse_no_text_uncounted():
    """A rule that parses a payload's text with ``json.loads`` would bring the fault back."""
    from pathlib import Path

    import dgi.rules
    for path in Path(dgi.rules.__file__).parent.glob("*.py"):
        for line in path.read_text().splitlines():
            assert "json.loads(" not in line or "json.loads(json.dumps(" in line, f"{path.name}: {line.strip()}"


# -- a snapshot from a peer, and a relay's reply --------------------------------------------------

def test_a_deeply_nested_snapshot_is_refused_and_its_chunk_fetched_again():
    for raw in (nested(20_000), "[" * 20_000, nested(MAX_SNAPSHOT_NESTING + 1), '{"scalars":' + nested(20_000) + "}"):
        with pytest.raises(SnapshotError, match="metadata is not JSON: JSON nested deeper"):
            parse_metadata(raw.encode(), chain_id="c", genesis_hash="g", height=1)
        restorer = Restorer({"chunks": [1] * 256, "l1": ["00" * 32] * 256})
        with pytest.raises(ChunkError, match="nested deeper"):
            restorer.apply(0, raw.encode())


def test_a_state_holding_the_deepest_operation_restores():
    """The snapshot's limit leaves room for the state's own levels above an operation's."""
    from dgi.registry import RegistryState
    state = RegistryState()
    state.records["liveness"] = {"n": {"a": {"b": {"c": json.loads(nested(MAX_NESTING))}}}}
    meta, chunks = make_snapshot(state, chain_id="c", genesis_hash="g", height=1, block_hash="sha256:" + "0" * 64)
    restorer = Restorer(parse_metadata(encode_metadata(meta), chain_id="c", genesis_hash="g", height=1))
    for i, chunk in enumerate(chunks):
        restorer.apply(i, chunk)
    assert restorer.done and any(_depth(v) > MAX_NESTING for _, _, v in restorer.leaves)


def test_a_relays_deeply_nested_reply_is_no_round(monkeypatch):
    from types import SimpleNamespace

    from dgi.beacon import HttpRelay
    relay = HttpRelay(SimpleNamespace(chain_hash="ab"), relays=("http://a", "http://b"))
    monkeypatch.setattr(relay, "_fetch", lambda url, deadline=None: DEEP.encode())
    assert relay(1) is None
