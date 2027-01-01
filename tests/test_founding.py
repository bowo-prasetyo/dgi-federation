"""The first genesis of a network (ADR 0020 §3.3, check 10 of §6): what it says, who signs it, and what one that calls itself
public is refused for."""

from __future__ import annotations

import hashlib
import json
from dataclasses import fields, replace
from pathlib import Path

import pytest

from dgi import environment, founding, versions
from dgi.beacon import quicknet
from dgi.canonical import hash_value
from dgi.cli import main
from dgi.consensus import (
    PUBLIC_LEAST,
    SIGN_BRANCH,
    SIGN_GENESIS,
    Ancestor,
    Branch,
    ConsensusParams,
    Founding,
    Genesis,
    GenesisError,
    Governance,
    Validator,
    add_signatures,
    check_identity,
    genesis_hash,
    public_gaps,
    record_hash,
    signed_record,
    signers,
)
from dgi.do import file_hash
from dgi.keys import (
    KeyFileError,
    KeyPair,
    is_validator_key,
    public_of,
    read_key,
    write_key,
    write_validator_key,
)
from dgi.orderer import Application, BlockStore
from dgi.versions import unfit

JOIN = Path(__file__).resolve().parent.parent / "docs" / "join"
TEXTS = ("document.md", "constitution.md", "member-criteria.md", "validator-criteria.md")


def key(name: str) -> KeyPair:
    return KeyPair.from_seed(hashlib.sha256(name.encode()).digest())


VALIDATORS, MEMBERS, CHECKERS = [f"v{i}" for i in range(4)], [f"m{i}" for i in range(5)], ["c0", "c1"]
EVERYBODY = {o: key(o) for o in (*VALIDATORS, *MEMBERS, *CHECKERS)}


def people() -> dict:
    return {"validators": [{"operator_id": o, "operator_public_key": key(o).public, "public_key": key(f"validator of {o}").public, "power": 1}
                           for o in VALIDATORS],
            "members": [{"operator_id": o, "public_key": key(o).public} for o in MEMBERS],
            "checker_operators": [{"operator_id": o, "public_key": key(o).public} for o in CHECKERS]}


@pytest.fixture
def choices(tmp_path) -> dict:
    """The example of the guide, with people in it and its texts beside it."""
    for t in TEXTS:
        (tmp_path / t).write_text(f"the text of {t}\n")
    return {**json.loads((JOIN / "genesis-choices.example.json").read_text()), **people()}


@pytest.fixture
def planned(choices, tmp_path) -> Genesis:
    return founding.plan(choices, tmp_path)


def signed(genesis: Genesis, *but: str) -> Genesis:
    """By the keys alone: ``founding.sign`` refuses where a library is missing, as in CI's jobs without CometBFT."""
    return add_signatures(genesis, {o: key(o).sign(genesis.chain_id, SIGN_GENESIS, signed_record(genesis, o)) for o in signers(genesis) if o not in but})


@pytest.fixture
def whole_install(monkeypatch):
    """As if every library of the release were here."""
    monkeypatch.setattr(environment, "not_as_made_for", list)


def starts(genesis: Genesis) -> Application:
    return Application(genesis.chain_id, BlockStore(None, genesis.chain_id, "application"), None, genesis=genesis)


def with_params(g: Genesis, **kw) -> Genesis:
    return replace(g, params=replace(g.params, **kw))


# -- what it is --------------------------------------------------------------------------------------------------------------

def test_the_example_of_the_guide_is_a_public_genesis(planned, tmp_path):
    assert planned.public and public_gaps(planned) == []
    assert planned.beacon == quicknet() and planned.params.guests and planned.params.vote_extensions
    assert planned.founding.document_hash == file_hash(str(tmp_path / "document.md"))
    assert planned.validator_criteria == file_hash(str(tmp_path / "validator-criteria.md"))
    assert planned.governance.constitution == file_hash(str(tmp_path / "constitution.md"))
    assert planned.governance.member_criteria == file_hash(str(tmp_path / "member-criteria.md"))
    assert planned.chain_id == "example-" + record_hash(planned)[len("sha256:"):][:32]
    assert set(signers(planned)) == set(EVERYBODY)


def test_a_genesis_without_it_says_and_hashes_what_it_did():
    plain = Genesis("a", (Validator(bytes(range(32)), 1),), ConsensusParams())
    assert not {"founding", "public"} & set(plain.to_dict())
    said = json.dumps(plain.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert genesis_hash(plain) == "sha256:" + hashlib.sha256(said).hexdigest()
    check_identity(plain)
    assert starts(plain).machine.first_version == versions.FIRST


def test_everything_in_it_is_in_its_name(planned):
    other = hash_value("another")
    g, f = planned.governance, planned.founding
    version = f.version
    for changed in (
            with_params(planned, guest_period=2_600_001), replace(planned, public=False), replace(planned, validator_criteria=other),
            replace(planned, governance=Governance(g.members, other, g.constitution)),
            replace(planned, governance=Governance(g.members, g.member_criteria, other)),
            replace(planned, founding=replace(f, document_hash=other)), replace(planned, founding=replace(f, genesis_time="2027-06-02T12:00:00Z")),
            replace(planned, founding=replace(f, version={**version, "source_hash": other})),
            replace(planned, checker_operators=(*planned.checker_operators, ("c2", key("c2").public))),
            replace(planned, validators=(*planned.validators[:3], replace(planned.validators[3], power=2)), public=False)):
        assert record_hash(changed) != record_hash(planned)
        with pytest.raises(GenesisError, match="isn't this genesis's"):
            check_identity(changed)


def test_signatures_change_neither_its_name_nor_its_hash(planned):
    whole = signed(planned)
    assert (record_hash(whole), genesis_hash(whole)) == (record_hash(planned), genesis_hash(planned)) and whole != planned
    starts(whole)


# -- check 10: what is refused ----------------------------------------------------------------------------------------------

def without_founding(g: Genesis) -> Genesis:
    return replace(g, founding=None)


def three_owners(g: Genesis) -> Genesis:
    k, _, _ = g.validator_operators[3]
    return replace(g, validator_operators=(*g.validator_operators[:3], (k, *g.validator_operators[0][1:])))


GAPS = {
    "nobody that it names has signed it": without_founding,
    "its beacon isn't drand's quicknet": lambda g: replace(g, beacon=None),
    "beacon isn't drand's quicknet": lambda g: replace(g, beacon=replace(quicknet(), genesis_time=quicknet().genesis_time + 1)),
    "it names no members": lambda g: replace(g, governance=None),
    "it has no validator_criteria": lambda g: replace(g, validator_criteria=None),
    "it names no checker_operators": lambda g: replace(g, checker_operators=()),
    "guests is off": lambda g: with_params(g, guests=False),
    "vote_extensions is off": lambda g: with_params(g, vote_extensions=False),
    "block_interval_ms is 0": lambda g: with_params(g, block_interval_ms=0),
    "min_validator_operators is 3, and has to be 4 at least": lambda g: with_params(g, min_validator_operators=3, max_operator_power_permille=333),
    "its validators have 3 operators, fewer than min_validator_operators (4)": three_owners,
    "one operator has more of the voting power than max_operator_power_permille (250) allows":
        lambda g: replace(g, validators=(replace(g.validators[0], power=2), *g.validators[1:])),
    **{f"{name} is {least - 1}, and has to be {least} at least": lambda g, name=name, least=least: with_params(g, **{name: least - 1})
       for name, least in PUBLIC_LEAST.items()},
    "checkpoints_without_grant is on": lambda g: with_params(g, checkpoints_without_grant=True),
    "local_mock_finality is on": lambda g: with_params(g, local_mock_finality=True),
}


@pytest.mark.parametrize("gap", GAPS)
def test_a_public_genesis_with_one_gap_is_refused_for_it_alone(planned, gap):
    with pytest.raises(GenesisError) as e:
        GAPS[gap](planned)
    also = 1 if "3 operators" in gap else 0  # one of three has more than a third of the power
    assert gap in str(e.value) and str(e.value).count(";") == also, e.value
    try:
        quiet = GAPS[gap](replace(planned, public=False))  # the same is allowed for a network that doesn't call itself public
    except GenesisError as other:
        assert "calls itself" not in str(other) and "public" not in str(other)
    else:
        assert len(public_gaps(quiet)) == 1 + also and any("nothing is missing" not in w and gap in w for w in founding.worth_knowing(quiet))


def test_a_public_network_starts_with_the_usual_periods_or_longer_ones(planned, choices, tmp_path):
    """ADR 0020 §12.1. The numbers are fixed here, so that another default doesn't change which genesis is refused."""
    assert PUBLIC_LEAST == {n: getattr(ConsensusParams(), n) for n in (
        "min_members", "member_term", "application_notice", "guest_period", "setting_notice", "setting_voting", "setting_wait",
        "rule_notice", "rule_voting", "rule_wait")}
    assert public_gaps(with_params(planned, **{n: v + 1 for n, v in PUBLIC_LEAST.items() if n != "min_members"})) == []
    one = {**choices, "members": choices["members"][:1], "params": {**choices["params"], "min_members": 1}}
    with pytest.raises(GenesisError, match="min_members is 1, and has to be 5 at least"):
        founding.plan(one, tmp_path)
    with pytest.raises(GenesisError, match=r"at least min_members \(5\) members"):
        founding.plan({**one, "params": choices["params"]}, tmp_path)
    assert len(founding.plan({**one, "public": False}, tmp_path).governance.members) == 1  # a network of one's own may
    short = {"rule_notice": 1, "rule_voting": 1, "rule_wait": 1, "setting_notice": 1, "setting_voting": 1, "setting_wait": 1}
    with pytest.raises(GenesisError) as e:
        founding.plan({**choices, "params": {**choices["params"], **short}}, tmp_path)
    assert all(f"{n} is 1, and has to be" in str(e.value) for n in short)


def test_all_gaps_are_named_at_once(planned):
    with pytest.raises(GenesisError) as e:
        with_params(replace(planned, public=False, beacon=None, governance=None), guests=False).__class__(
            "x", planned.validators, ConsensusParams(), public=True)
    assert all(w in str(e.value) for w in ("signed", "beacon", "members", "validator_criteria", "checker_operators", "guests", "0 operators"))


@pytest.mark.parametrize("value", [1, "true", None, "yes", [True]])
def test_public_is_true_or_not_there(planned, value):
    with pytest.raises(GenesisError, match="public is true"):
        replace(planned, public=value)


@pytest.mark.parametrize("who", [VALIDATORS[2], MEMBERS[4], CHECKERS[1]])
def test_one_signature_missing_or_changed(planned, who):
    with pytest.raises(GenesisError, match=rf"{who} hasn't signed the genesis \(1 of 11 missing"):
        starts(signed(planned, who))
    whole = signed(planned)
    given = dict(whole.founding.signatures)

    def put(s: str | None, name: str = who) -> Genesis:
        return replace(whole, founding=replace(whole.founding, signatures=tuple(sorted({**given, name: s}.items()))))
    record, name = signed_record(whole, who), whole.chain_id
    for wrong in (given[next(o for o in given if o != who)], key("another").sign(name, SIGN_GENESIS, record), key(who).sign(name, SIGN_BRANCH, record),
                  key(who).sign("another-network", SIGN_GENESIS, record), ""):
        with pytest.raises(GenesisError, match=f"{who}'s signature of the genesis is wrong"):
            starts(put(wrong))
        with pytest.raises(GenesisError, match="isn't one of this genesis"):
            add_signatures(planned, {who: wrong})
    with pytest.raises(GenesisError, match="zed signed the genesis, and has neither"):
        starts(put(key("zed").sign(name, SIGN_GENESIS, signed_record(whole, "zed")), "zed"))
    starts(whole)


def test_a_name_that_is_not_its_own(planned):
    whole = signed(planned)
    with pytest.raises(GenesisError, match="name ends in the hash of its record"):
        check_identity(replace(whole, chain_id="example"))
    with pytest.raises(GenesisError):
        check_identity(replace(whole, chain_id="example-" + "0" * 32))


def test_what_a_founding_record_does_not_take(planned):
    said = planned.founding.to_dict()
    assert Founding.from_dict(json.loads(json.dumps(said))) == planned.founding
    for wrong in ({**said, "document_hash": "abc"}, {**said, "genesis_time": "2027-06-01 12:00"}, {**said, "genesis_time": "2027-6-1T12:00:00Z"},
                  {**said, "genesis_time": "2027-02-30T12:00:00Z"}, {**said, "genesis_time": 5}, {**said, "version": versions.FIRST},
                  {**said, "version": {**said["version"], "number": 0}}, {**said, "note": "x"}, {k: v for k, v in said.items() if k != "version"}, None, [],
                  {**said, "signatures": [{"operator_id": "b", "signature": "x"}, {"operator_id": "a", "signature": "x"}]},
                  {**said, "signatures": [{"operator_id": "a", "signature": "x"}] * 2}, {**said, "signatures": [{"operator_id": "a", "signature": 1}]},
                  {**said, "signatures": [{"operator_id": "a", "signature": "x", "more": 1}]}):
        with pytest.raises(GenesisError):
            Founding.from_dict(wrong)


def test_it_starts_under_the_release_and_environment_that_it_names(planned):
    app = starts(signed(planned))
    assert app.machine.first_version == planned.founding.version and unfit(app.machine.first_version, 1) is None
    other = {**planned.founding.version, "source_hash": hash_value("another release")}
    assert "Install the release with source hash " + other["source_hash"] in unfit(other, 1)


def test_it_is_a_networks_first_and_names_operators(planned):
    branch = Branch(Ancestor("a", hash_value("g"), 5, hash_value("b"), hash_value("s")), hash_value("d"), planned.founding.version, (), hash_value("f"))
    with pytest.raises(GenesisError, match="a network's first or a branch's, not both"):
        replace(planned, branch=branch)
    with pytest.raises(GenesisError, match="names its validators' operators: they sign it"):
        Genesis("a", planned.validators, founding=planned.founding)


# -- the plan -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("change, words", [
    ({"name": None}, "1 to 17 letters"), ({"name": "a" * 18}, "1 to 17 letters"), ({"note": 1}, "unknown choices: note"),
    ({"params": {"gusts": True}}, "unknown parameters: gusts"), ({"params": []}, "params is an object"),
    ({"document": "@none.md"}, "none.md: No such file"), ({"document": "a text"}, "document is the hash of a text, or @FILE"), ({"document": None}, "document_hash"),
    ({"constitution": None}, "names members, constitution and member_criteria, and this only members, member_criteria"),
    ({"members": [{"operator_id": "m0"}]}, "members is a list, and each in it is {operator_id, public_key}"), ({"members": "m0"}, "members is a list"),
    ({"validators": []}, "validator"), ({"beacon": "mainnet"}, "beacon is"), ({"beacon": {"source": "drand"}}, "beacon is"), ({"beacon": None}, "drand's quicknet"),
    ({"genesis_time": "soon"}, "genesis_time is a time in UTC"), ({"public": "yes"}, "public is true"),
    ({"validators": [{**people()["validators"][0], "public_key": "ed25519:x"}]}, "as dgi key show prints it"),
    ({"validators": [{**people()["validators"][0], "public_key": 5}]}, "as dgi key show prints it"),
    ({"validators": [{**v, "operator_id": "a\x1b[2Jb" if i == 0 else v["operator_id"]} for i, v in enumerate(people()["validators"])]}, "an operator_id is 1 to 128"),
    ({"validators": [{**v, "public_key": key(VALIDATORS[1]).public if i == 0 else v["public_key"]} for i, v in enumerate(people()["validators"])]}, "a key is used twice"),
    ({"members": [*people()["members"], {"operator_id": "m9", "public_key": key("m1").public}]}, "a key"),
    ({"checker_operators": [people()["checker_operators"][0], {"operator_id": "c9", "public_key": key("v1").public}]}, "a key is used twice"),
    ({"checker_operators": [{"operator_id": "v0", "public_key": key("x").public}, people()["checker_operators"][0]]}, "v0 is given two keys"),
])
def test_what_cannot_be_planned(choices, tmp_path, change, words):
    with pytest.raises(ValueError) as e:
        founding.plan({**choices, **change}, tmp_path)
    assert words in str(e.value), e.value


def test_what_a_plan_needs(choices, tmp_path):
    for name in founding.NEEDED:
        with pytest.raises(founding.FoundingError, match=f"don't say {name}"):
            founding.plan({k: v for k, v in choices.items() if k != name}, tmp_path)
    with pytest.raises(founding.FoundingError, match="a JSON object"):
        founding.plan([], tmp_path)


def test_a_network_that_does_not_call_itself_public_needs_little(choices, tmp_path):
    g = founding.plan({k: choices[k] for k in founding.NEEDED} | {"document": hash_value("d")}, tmp_path)
    assert not g.public and g.governance is None and set(signers(g)) == set(VALIDATORS)
    starts(signed(g))
    said = " ".join(founding.worth_knowing(g))
    assert "It couldn't, because" in said and "it names no members" in said
    assert "nothing is missing" in " ".join(founding.worth_knowing(replace(founding.plan(choices, tmp_path), public=False)))


def test_who_can_sign_what(planned, monkeypatch, whole_install):
    assert founding.sign(planned, "v0", key("v0")) == signed(planned, *(o for o in EVERYBODY if o != "v0"))
    with pytest.raises(founding.FoundingError, match="gives operator zed no place"):
        founding.sign(planned, "zed", key("zed"))
    with pytest.raises(founding.FoundingError, match="isn't the key of operator v0"):
        founding.sign(planned, "v0", key("v1"))
    with pytest.raises(founding.FoundingError, match="no genesis that dgi genesis plan made"):
        founding.sign(Genesis("a", planned.validators), "v0", key("v0"))
    monkeypatch.setattr(versions, "RUNNING", hash_value("another release"))
    with pytest.raises(founding.FoundingError, match="it starts with the release with source hash"):
        founding.sign(planned, "v0", key("v0"))
    with pytest.raises(GenesisError, match="no genesis that anybody signs"):
        add_signatures(Genesis("a", planned.validators), {})


# -- the check ---------------------------------------------------------------------------------------------------------------

def test_every_parameter_that_counts_blocks_is_shown_as_time(planned):
    """A new period has to be put on the list: these are the parameters that aren't one, by what they are."""
    counts = ("max_block_bytes", "max_deadline_operation_bytes", "g_max", "e_max", "max_comparisons_per_block", "max_retirements_per_block",
              "max_open_calibration_sets", "max_operator_power_permille", "min_validator_operators", "validator_seats", "validator_terms_in_a_row",
              "min_members", "office_terms_in_a_row", "coin_supply", "coin_new", "coin_role_price", "coin_fee", "max_beacon_rounds_per_block")
    milliseconds = ("block_interval_ms", "beacon_margin_ms", "beacon_skew_ms")
    switches = tuple(f.name for f in fields(ConsensusParams) if isinstance(f.default, bool))
    assert {f.name for f in fields(ConsensusParams)} == {*founding.PERIODS, *counts, *milliseconds, *switches}
    rows = {r["name"]: r for r in founding.periods(planned.params, 2000)}
    assert rows["member_term"] == {"name": "member_term", "what": "a membership, unless it is renewed", "blocks": 15_000_000, "lasts": "about 347 days"}
    assert rows["validator_trial"]["lasts"] == "about 2 days" and rows["registration_window"]["lasts"] == "about 33 minutes"
    assert not {"validator_term", "office_term", "coin_period"} & set(rows)  # they are off
    assert "guest_period" not in {r["name"] for r in founding.periods(replace(planned.params, guests=False), 1)}


def test_what_the_check_says(planned, tmp_path, whole_install):
    (tmp_path / "other.md").write_text("another text")
    half = signed(planned, "m3", "c0")
    r = founding.check(half, 1210, (tmp_path / "constitution.md", tmp_path / "other.md"))
    assert r["not_signed"] == ["c0", "m3"] and r["public"] and r["measured"] and r["block_ms"] == 1210 and r["other_release"] == []
    assert any("other.md isn't one of the texts" in p for p in r["problems"]) and any("c0 hasn't signed" in p for p in r["problems"]) and len(r["problems"]) == 2
    assert r["texts"]["constitution"]["file"] == str(tmp_path / "constitution.md") and r["texts"]["document"]["file"] is None
    assert r["params"] == {"vote_extensions": True, "guests": True, "application_notice": 604800, "validator_trial": 86400}
    assert next(p for p in r["people"] if p["operator_id"] == "v1")["is"] == [f"validator {key('validator of v1').public} with 1 of 4 votes"]
    said = founding.describe(r)
    for o, k in EVERYBODY.items():
        assert f"{'NOT YET' if o in ('c0', 'm3') else 'signed '} {o}  {k.public}" in said
    for words in ("drand's quicknet", "(this one)", "at 1210 ms a block, as measured", "a public network", "guests = true", planned.chain_id,
                  "begins         2027-06-01T12:00:00Z", "exactly min_members (5)", "have no terms", "about 210 days", "declared_operators is off"):
        assert words in said, words
    whole = founding.check(signed(planned))
    assert whole["problems"] == [] and not whole["measured"] and "give what you measured" in founding.describe(whole) and "Problems" not in founding.describe(whole)
    assert "The network stops when" not in said
    uneven = replace(planned, public=False, validators=(replace(planned.validators[0], power=2), *planned.validators[1:]))
    assert "stops when one of these is gone: v0." in " ".join(founding.worth_knowing(uneven))
    coin = next(w for w in founding.worth_knowing(with_params(planned, coin=True, coin_supply=10**9, coin_role_price=1, coin_fee=1)) if "coin" in w)
    assert coin == "It has a coin from the start."
    with pytest.raises(founding.FoundingError, match="no genesis that dgi genesis plan made"):
        founding.check(Genesis("a", planned.validators))


def test_a_check_with_another_release(planned, monkeypatch, whole_install):
    monkeypatch.setattr(versions, "RUNNING", hash_value("another release"))
    r = founding.check(planned)
    assert len(r["other_release"]) == 1 and "This isn't the release" in founding.describe(r) and "(this one)" not in founding.describe(r)


def test_another_python_is_another_environment(planned):
    version = planned.founding.version
    other = replace(planned, founding=replace(planned.founding, version={**version, "environment": {**version["environment"], "python": "3.9"}}))
    assert [w for w in founding.release_problems(other) if "3.9" in w]
    with pytest.raises(founding.FoundingError, match="3.9"):
        founding.sign(other, "v0", key("v0"))


# -- a validator's key before there is a node ---------------------------------------------------------------------------------

def test_a_validators_key_as_cometbft_keeps_it(tmp_path):
    path, k = tmp_path / "validator.json", key("a validator")
    write_validator_key(path, k)
    assert path.stat().st_mode & 0o777 == 0o600 and public_of(path) == (k.public, False) and read_key(path).public == k.public and is_validator_key(path)
    with pytest.raises(KeyFileError, match="exists"):
        write_validator_key(path, k)
    write_key(tmp_path / "operator.key", k, None)
    assert not is_validator_key(tmp_path / "operator.key")
    doc = json.loads(path.read_text())
    path.write_text(json.dumps({**doc, "address": "00" * 20}))
    with pytest.raises(KeyFileError):
        is_validator_key(path)


def test_the_command_that_makes_one(tmp_path, capsys):
    assert main(["key", "new", "--validator", str(tmp_path / "v.json")]) == 0
    assert capsys.readouterr().out.strip() == read_key(tmp_path / "v.json").public
    assert main(["key", "new", "--validator", str(tmp_path / "v.json")]) == 1 and "exists" in capsys.readouterr().err


# -- the file, and the commands -----------------------------------------------------------------------------------------------

def load(path: Path) -> Genesis:
    return pytest.importorskip("dgi.cometbft.app").load_genesis(path)


def test_the_file_says_all_of_it_and_nothing_else(planned, tmp_path):
    pytest.importorskip("google.protobuf")
    from dgi.cometbft.app import GenesisMismatch, named_environment

    path, whole = tmp_path / "genesis.json", signed(planned)
    founding.write(path, whole)
    assert load(path) == whole and named_environment(path) == whole.founding.version["environment"]
    doc = json.loads(path.read_text())
    assert doc["consensus_params"]["abci"]["vote_extensions_enable_height"] == "1" and doc["genesis_time"] == "2027-06-01T12:00:00Z"

    def changed(*at: str, to) -> Path:
        other = json.loads(json.dumps(doc))
        place = other
        for k in at[:-1]:
            place = place[k]
        place[at[-1]] = to
        path.write_text(json.dumps(other))
        return path
    # What only CometBFT reads is in no signature, so a node compares it with what was signed.
    for at, to, part in ((("genesis_time",), "2027-06-01T13:00:00Z", "genesis_time"), (("consensus_params", "evidence", "max_age_num_blocks"), "1", "consensus_params"),
                         (("consensus_params", "block", "max_gas"), "5", "consensus_params"), (("initial_height",), "7", "initial_height"),
                         (("app_hash",), "AB", "app_hash"), (("note",), "x", "note")):
        with pytest.raises(GenesisMismatch, match=f"otherwise than what was signed in {part}"):
            load(changed(*at, to=to))
    with pytest.raises(GenesisMismatch, match="in the version it names"):
        load(changed("app_state", "dgi", "environment", to=whole.founding.version["environment"]))
    with pytest.raises(GenesisError, match="public"):
        load(changed("app_state", "dgi", "params", "guests", to=False))
    with pytest.raises(GenesisError, match="public is true"):
        load(changed("app_state", "dgi", "public", to="yes"))
    assert int(doc["consensus_params"]["block"]["max_bytes"]) == whole.params.max_block_bytes + 1024 * 1024  # as net.py gives it
    plain = founding.cometbft_genesis(with_params(replace(planned, public=False), vote_extensions=False))
    assert plain["consensus_params"]["abci"]["vote_extensions_enable_height"] == "0"
    path.write_text(json.dumps(doc, sort_keys=True))  # the order of the fields says nothing
    assert load(path) == whole


def test_a_restart_after_a_recovery_keeps_what_was_signed(planned, tmp_path):
    pytest.importorskip("google.protobuf")
    from dgi.cometbft.app import GenesisMismatch
    from dgi.cometbft.recovery import restart_genesis

    path, whole = tmp_path / "genesis.json", signed(planned)
    point = {"height": 9, "block_hash": hash_value("b"), "app_hash": hash_value("a")}
    path.write_text(json.dumps(restart_genesis(founding.cometbft_genesis(whole), point)))
    again = load(path)
    assert again.recovery.height == 9 and again.founding == whole.founding and again.public
    check_identity(again)
    with pytest.raises(GenesisMismatch, match="otherwise than what was signed in genesis_time"):
        path.write_text(json.dumps({**json.loads(path.read_text()), "genesis_time": "2027-06-01T13:00:00Z"}))
        load(path)


def test_the_commands(choices, tmp_path, capsys, monkeypatch):
    pytest.importorskip("google.protobuf")
    chosen, path = tmp_path / "choices.json", tmp_path / "genesis.json"
    chosen.write_text(json.dumps(choices))

    def run(*args) -> tuple[int, str, str]:
        code = main(["genesis", *map(str, args)])
        return code, *capsys.readouterr()
    code, out, _ = run("plan", "--choices", chosen, "--out", path)
    assert code == 0 and "Nobody has signed it yet" in out
    assert run("plan", "--choices", chosen, "--out", path)[2] == f"error: {path} is there already\n"
    chosen.write_text("[")
    assert run("plan", "--choices", chosen, "--out", tmp_path / "x")[0] == 1 and not (tmp_path / "x").exists()
    original = path.read_bytes()
    copies = []
    for o, k in EVERYBODY.items():
        k.save(tmp_path / f"{o}.key")
        copies.append(tmp_path / f"copy-{o}.json")
        copies[-1].write_bytes(original)
    mine = ("sign", "--genesis", copies[0], "--operator-id", "v0", "--key", tmp_path / "v0.key")
    monkeypatch.setattr("builtins.input", lambda _="": "no")
    assert run(*mine)[2] == "error: nothing was signed\n" and copies[0].read_bytes() == original
    (tmp_path / "false.md").write_text("another")
    code, _, err = run(*mine, "--yes", "--text", tmp_path / "false.md")
    assert code == 1 and "nothing was signed: " in err and "false.md isn't one of" in err and copies[0].read_bytes() == original
    monkeypatch.setattr("builtins.input", lambda _="": "yes")
    assert run(*mine, "--block-ms", "1500", "--text", tmp_path / "document.md")[0] == 0
    for o, c in list(zip(EVERYBODY, copies, strict=True))[1:]:
        assert run("sign", "--genesis", c, "--operator-id", o, "--key", tmp_path / f"{o}.key", "--yes")[0] == 0
    code, out, _ = run("collect", "--genesis", path, *copies[:-1])
    assert code == 1 and out == "Not signed yet: c1\n"
    assert run("check", "--genesis", path)[0] == 1
    code, out, _ = run("collect", "--genesis", path, copies[-1])
    assert code == 0 and out.rstrip().endswith(file_hash(str(path)))
    assert run("check", "--genesis", path, "--block-ms", "1500")[0] == 0
    code, out, _ = run("check", "--genesis", path, "--json")
    assert code == 0 and json.loads(out)["not_signed"] == []
    starts(load(path))
    chosen.write_text(json.dumps({**choices, "genesis_time": "2027-07-01T12:00:00Z"}))
    assert run("plan", "--choices", chosen, "--out", tmp_path / "second.json")[0] == 0
    assert "is another genesis" in run("collect", "--genesis", path, tmp_path / "second.json")[2]
