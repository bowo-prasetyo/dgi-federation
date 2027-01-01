"""The first genesis of a network: its choices, the signatures of everybody it names, and the check of both (ADR 0020 §3.3).

``dgi genesis`` is made of these. What a node asks of such a genesis when it starts is in :mod:`dgi.consensus`
(``check_identity``, ``public_gaps``), and, for what CometBFT reads of it, in :func:`differences`.
"""

from __future__ import annotations

import base64
import json
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

from . import environment, versions
from .beacon import BeaconError, DrandChain, quicknet
from .consensus import (
    SIGN_GENESIS,
    ConsensusParams,
    Founding,
    Genesis,
    GenesisError,
    Governance,
    Validator,
    add_signatures,
    check_identity,
    consensus_key_bytes,
    consensus_key_text,
    is_hash,
    own_name,
    public_gaps,
    record_hash,
    signed_record,
    signers,
)
from .do import file_hash, span
from .keys import KeyPair

NEEDED = {"name", "document", "genesis_time", "validators"}
OPTIONAL = {"public", "beacon", "params", "members", "constitution", "member_criteria", "validator_criteria", "checker_operators"}
TEXTS = ("document", "constitution", "member_criteria", "validator_criteria")
# What CometBFT's file says beside that: as CometBFT v0.40.1 makes it, with the sizes and the switch that our parameters set.
EVIDENCE = {"max_age_num_blocks": "100000", "max_age_duration": "172800000000000", "max_bytes": "1048576"}

# Parameters that count blocks, for what each is, and the parameter that it means nothing without (ADR 0020 §3.3 item 15).
PERIODS: dict[str, tuple[str, str | None]] = {
    "application_notice": ("an application is open to view before the vote", None),
    "application_life": ("an application ends at the latest", None),
    "validator_trial": ("a new validator is on trial", None),
    "validator_proposal_window": ("a proposal by validators ends at the latest", None),
    "validator_term": ("a validator's term", "validator_term"),
    "member_term": ("a membership, unless it is renewed", None),
    "setting_notice": ("a change of a setting: to look at it", None),
    "setting_voting": ("a change of a setting: to vote", None),
    "setting_wait": ("a change of a setting: to wait", None),
    "rule_notice": ("a change of a rule: to look at it", None),
    "rule_voting": ("a change of a rule: to vote", None),
    "rule_wait": ("a change of a rule: to wait", None),
    "office_term": ("a term in an office", "presidium"),
    "office_report_period": ("between two reports of an office", "presidium"),
    "coin_period": ("between two times that new coins are made", "coin"),
    "guest_period": ("an owner vouches for five; a guest may be idle", "guests"),
    "node_suspension_max": ("the validators suspend a node, at most", None),
    "registration_window": ("a registration of work is valid, at most", None),
    "assignment_window": ("work waits for its draw, at most", None),
    "workflow_retention": ("finished work stays in the state, at least", None),
    "calibration_reveal_window": ("to reveal a calibration set", None),
    "calibration_score_window": ("to score it after that", None),
}


class FoundingError(ValueError):
    """This genesis can't be planned or signed."""


# -- the plan -----------------------------------------------------------------------------------------------------------

def _text(choices: dict[str, Any], name: str, beside: Path) -> str | None:
    """The hash of a text: as it is, or ``@FILE``, which lies beside the choices."""
    said = choices.get(name)
    if said is None or is_hash(said):
        return said
    if not isinstance(said, str) or not said.startswith("@"):
        raise FoundingError(f"{name} is the hash of a text, or @FILE for the one in that file")
    try:
        return file_hash(str(beside / said[1:]))
    except OSError as e:
        raise FoundingError(f"{name}: {beside / said[1:]}: {e.strerror}") from None


def _people(choices: dict[str, Any], name: str, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    said = choices.get(name, [])
    if not isinstance(said, list) or any(not isinstance(p, dict) or set(p) != set(keys) for p in said):
        raise FoundingError(f"{name} is a list, and each in it is {{{', '.join(keys)}}}")
    return said


def _beacon(said: Any) -> DrandChain | None:
    if said is None:
        return None
    if said == "quicknet":
        return quicknet()
    try:
        return DrandChain.from_dict(said)
    except BeaconError as e:
        raise FoundingError(f"beacon is \"quicknet\", or another drand network's chain information: {e}") from None


def plan(choices: Any, beside: Path = Path()) -> Genesis:
    """The first genesis of a network, not signed yet, for this release and this environment. ``beside``: where the files lie
    that the choices name."""
    if not isinstance(choices, dict):
        raise FoundingError("the choices are a JSON object")
    if missing := sorted(NEEDED - set(choices)):
        raise FoundingError(f"the choices don't say {', '.join(missing)}")
    if unknown := sorted(set(choices) - NEEDED - OPTIONAL):
        raise FoundingError(f"unknown choices: {', '.join(unknown)}")
    texts = {t: _text(choices, t, beside) for t in TEXTS}
    params = choices.get("params", {})
    if not isinstance(params, dict) or (unknown := sorted(set(params) - {f.name for f in fields(ConsensusParams)})):
        raise FoundingError(f"unknown parameters: {', '.join(unknown)}" if isinstance(params, dict) else "params is an object")
    governed = [n for n in ("members", "constitution", "member_criteria") if choices.get(n)]
    if governed and len(governed) < 3:
        raise FoundingError(f"a network with members names members, constitution and member_criteria, and this only {', '.join(governed)}")
    people = _people(choices, "validators", ("operator_id", "operator_public_key", "public_key", "power"))
    members = _people(choices, "members", ("operator_id", "public_key"))
    checkers = _people(choices, "checker_operators", ("operator_id", "public_key"))
    try:
        raw = [consensus_key_bytes(v["public_key"]) for v in people]
    except (ValueError, TypeError, AttributeError):
        raise FoundingError("a validator's public_key is as dgi key show prints it") from None
    draft = Genesis(
        choices["name"] if isinstance(choices["name"], str) else "", tuple(Validator(k, v["power"]) for k, v in zip(raw, people, strict=True)),
        ConsensusParams(**params), checker_operators=tuple((c["operator_id"], c["public_key"]) for c in checkers),
        validator_operators=tuple((k.hex(), v["operator_id"], v["operator_public_key"]) for k, v in zip(raw, people, strict=True)),
        beacon=_beacon(choices.get("beacon")), validator_criteria=texts["validator_criteria"],
        governance=Governance(tuple((m["operator_id"], m["public_key"]) for m in members), str(texts["member_criteria"]), str(texts["constitution"])) if governed else None,
        founding=Founding(str(texts["document"]), choices["genesis_time"],
                          {"number": max(versions.KNOWN), "source_hash": versions.RUNNING, "environment": environment.pinned()}),
        public=choices.get("public", False))
    return replace(draft, chain_id=own_name(draft.chain_id, draft))


# -- as CometBFT's genesis.json ------------------------------------------------------------------------------------------

def cometbft_genesis(genesis: Genesis) -> dict[str, Any]:
    """The whole file, each field of it from what was signed: two people who have the same genesis have the same file."""
    from .cometbft.net import CMT_BLOCK_OVERHEAD

    founding, params, said = genesis.founding, genesis.params, genesis.to_dict()
    assert founding is not None
    return {
        "genesis_time": founding.genesis_time, "chain_id": genesis.chain_id, "initial_height": "1",
        "consensus_params": {
            "block": {"max_bytes": str(params.max_block_bytes + CMT_BLOCK_OVERHEAD), "max_gas": "-1"}, "evidence": dict(EVIDENCE),
            "validator": {"pub_key_types": ["ed25519"]}, "version": {"app": "0"},
            "abci": {"vote_extensions_enable_height": "1" if params.vote_extensions else "0"}, "authority": {"authority": ""}},
        "validators": [{"address": v.address, "pub_key": {"type": "tendermint/PubKeyEd25519", "value": base64.b64encode(v.public_key).decode()},
                        "power": str(v.power), "name": ""} for v in genesis.validators],
        "app_hash": "",
        "app_state": {"dgi": {k: v for k, v in said.items() if k not in ("chain_id", "validators") and (k != "recoveries" or v)}}}


def differences(genesis: Genesis, doc: dict[str, Any]) -> list[str]:
    """Which parts of a ``genesis.json`` aren't what this genesis, which was read from it, gives. A restart after a recovery
    changes where the chain goes on, and nothing else (ADR 0007 §21)."""
    want = cometbft_genesis(genesis)
    free = {"initial_height", "app_hash"} if genesis.recoveries else set()
    return sorted(k for k in {*want, *doc} - free if json.dumps(doc.get(k), sort_keys=True) != json.dumps(want.get(k), sort_keys=True))


def write(path: Path, genesis: Genesis) -> None:
    path.write_text(json.dumps(cometbft_genesis(genesis), indent=2) + "\n", encoding="utf-8")


# -- signatures --------------------------------------------------------------------------------------------------------------

def sign(genesis: Genesis, operator_id: str, key: KeyPair) -> Genesis:
    """The genesis with this operator's signature, given by somebody who runs the release that it names."""
    if genesis.founding is None:
        raise FoundingError(f"{genesis.chain_id} is no genesis that dgi genesis plan made")
    want = signers(genesis)
    if operator_id not in want:
        raise FoundingError(f"the genesis gives operator {operator_id} no place: it joins later, as anybody can")
    if want[operator_id] != key.public:
        raise FoundingError(f"this isn't the key of operator {operator_id} that the genesis names")
    if found := release_problems(genesis):
        raise FoundingError("; ".join(found))
    return add_signatures(genesis, {operator_id: key.sign(genesis.chain_id, SIGN_GENESIS, signed_record(genesis, operator_id))})


def release_problems(genesis: Genesis) -> list[str]:
    """Why this release, here, isn't what the network would start with."""
    assert genesis.founding is not None
    version = genesis.founding.version
    out = [] if version["source_hash"] == versions.RUNNING else [
        f"it starts with the release with source hash {version['source_hash']}, and this one has {versions.RUNNING}"]
    return out + environment.differences(version["environment"], seed=False)


# -- the check ---------------------------------------------------------------------------------------------------------------

def periods(params: ConsensusParams, block_ms: float) -> list[dict[str, Any]]:
    """Every period that is counted in blocks, and how long it takes at ``block_ms`` a block (item 15)."""
    return [{"name": n, "what": what, "blocks": getattr(params, n), "lasts": span(getattr(params, n) * block_ms)}
            for n, (what, needs) in PERIODS.items() if needs is None or getattr(params, needs)]


def worth_knowing(genesis: Genesis) -> list[str]:
    """What is allowed, and what those who sign should have chosen knowingly."""
    p, out = genesis.params, []
    if not genesis.public:
        out.append("It doesn't say that it is public. " + ("It could: nothing is missing." if not public_gaps(genesis) else
                                                            "It couldn't, because " + "; ".join(public_gaps(genesis)) + "."))
    if not p.validator_term:
        out.append("Validators have no terms: one stays until it leaves or is voted out. No vote can change this later, only a new version of the software.")
    if p.coin:
        out.append("It has a coin from the start.")
    if not p.declared_operators:
        out.append("An answer can count as independent though neither operator has said who owns it (declared_operators is off).")
    spare = (sum(v.power for v in genesis.validators) - 1) // 3
    alone = [o for (_, o, _), v in zip(genesis.validator_operators, genesis.validators, strict=True) if v.power > spare]
    if alone:
        out.append(f"The network stops when one of these is gone: {', '.join(alone)}.")
    if genesis.governance is not None and len(genesis.governance.members) == p.min_members:
        out.append(f"It has exactly min_members ({p.min_members}) members: if one goes, no rule can change until the validators have let in another.")
    return out


def check(genesis: Genesis, block_ms: float | None = None, texts: tuple[Path, ...] = ()) -> dict[str, Any]:
    """What somebody should know before signing it, or before joining the network. ``block_ms``: how long a block takes, as
    it was measured. ``texts``: files that should be the ones it names."""
    founding = genesis.founding
    if founding is None:
        raise FoundingError(f"{genesis.chain_id} is no genesis that dgi genesis plan made" + (": dgi branch check is for a branch" if genesis.branch else ""))
    hashes = {"document": founding.document_hash, "validator_criteria": genesis.validator_criteria,
              **({"constitution": genesis.governance.constitution, "member_criteria": genesis.governance.member_criteria} if genesis.governance else {})}
    found, problems = {}, []
    for path in texts:
        which = [n for n, h in hashes.items() if h == file_hash(str(path))]
        found |= dict.fromkeys(which, str(path))
        if not which:
            problems.append(f"{path} isn't one of the texts that it names")
    want, given = signers(genesis), dict(founding.signatures)
    missing = [o for o in want if o not in given]
    try:
        check_identity(genesis)
    except GenesisError as e:
        problems.append(str(e))
    members = dict(genesis.governance.members) if genesis.governance else {}
    validators = {k: v for v in genesis.validators for k in [v.public_key.hex()]}
    people: dict[str, dict[str, Any]] = {o: {"operator_id": o, "key": k, "signed": o in given, "is": []} for o, k in want.items()}
    for k, o, _ in genesis.validator_operators:
        v = validators[k]
        people[o]["is"].append(f"validator {consensus_key_text(v.public_key)} with {v.power} of {genesis.total_power} votes")
    for o in members:
        people[o]["is"].append("member")
    for o, _ in genesis.checker_operators:
        people[o]["is"].append("runs checkers")
    return {
        "network_id": genesis.chain_id, "public": genesis.public, "record_hash": record_hash(genesis), "begins": founding.genesis_time,
        "version": founding.version, "other_release": release_problems(genesis),
        "beacon": None if genesis.beacon is None else "drand's quicknet" if genesis.beacon == quicknet() else genesis.beacon.to_dict(),
        "texts": {n: {"hash": h, "file": found.get(n)} for n, h in hashes.items()}, "people": list(people.values()), "not_signed": missing,
        "params": {f.name: getattr(genesis.params, f.name) for f in fields(ConsensusParams) if getattr(genesis.params, f.name) != f.default},
        "block_ms": block_ms or genesis.params.block_interval_ms, "measured": block_ms is not None,
        "periods": periods(genesis.params, block_ms or genesis.params.block_interval_ms), "worth_knowing": worth_knowing(genesis), "problems": problems}


def describe(report: dict[str, Any]) -> str:
    """The same in words."""
    r, lines = report, []
    lines += [f"{r['network_id']}: the first genesis of {'a public network' if r['public'] else 'a network that does not say it is public'}",
              f"  begins         {r['begins']}", f"  beacon         {r['beacon'] or 'the stand-in, which anybody can compute in advance'}",
              f"  release        {r['version']['source_hash']}" + (" (this one)" if not r["other_release"] else ""),
              f"  environment    {environment.describe(r['version']['environment'])}", "", "Its texts:"]
    for name, t in r["texts"].items():
        lines.append(f"  {name:<19}{t['hash'] or 'none'}" + (f"  = {t['file']}" if t["file"] else "  (compare it with --text FILE)" if t["hash"] else ""))
    lines += ["", "Whom it names:"]
    for p in r["people"]:
        lines.append(f"  {'signed ' if p['signed'] else 'NOT YET'} {p['operator_id']}  {p['key']}")
        lines += [f"            {what}" for what in p["is"]]
    lines += ["", "Settings that aren't the usual ones:", *[f"  {n} = {json.dumps(v)}" for n, v in r["params"].items()]]
    lines += ["", f"How long its periods are, at {r['block_ms']:g} ms a block" +
              (", as measured:" if r["measured"] else ", the pause between blocks alone. Real blocks take longer: give what you measured with --block-ms")]
    lines += [f"  {p['blocks']:>11,}  {p['lasts']:<14} {p['what']} ({p['name']})" for p in r["periods"]]
    lines += ["", "Worth knowing:", *[f"  - {w}" for w in r["worth_knowing"]]]
    for title, rows in (("This isn't the release or the environment that it starts with:", r["other_release"]), ("Problems:", r["problems"])):
        lines += ["", title, *[f"  - {w}" for w in rows]] if rows else []
    return "\n".join(lines)
