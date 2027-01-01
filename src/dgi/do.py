"""``dgi do``: every operation that a person sends, made from its builder, shown, signed and sent (ADR 0020 §3.1 item 2).

The options of each command are the parameters of the operation's builder, so a new operation needs one line in :data:`PERSON`.
What the ledger knows (the next number, the version that an operation is for) is asked of the operator's own node
(:mod:`dgi.operator_view`). Nothing is written or sent before the person has seen every field and said yes."""

from __future__ import annotations

import argparse
import getpass
import importlib
import inspect
import json
import re
import sys
import time
import types
import typing
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .keys import KEY_PREFIX, KeyFileError, KeyPair, password_from_env, read_key
from .schemas import SchemaError, operation_schema, validate_operation

# An operation that a person decides on -> what builds it. ``@``: a function of this module, which needs the node's config too.
PERSON = {
    "activateNode": "operations:build_activation",
    "announceAbsence": "offices:build_absence",
    "answerChallenge": "admission:build_answer",
    "answerStatement": "statements:build_statement_answer",
    "applyMember": "membership:build_member_application",
    "applyValidator": "admission:build_application",
    "approveValidatorChange": "validators:build_approval",
    "challengeApplication": "admission:build_challenge",
    "containNodes": "incidents:build_contain",
    "declareAffiliation": "validators:build_affiliation",
    "declareReady": "rule_changes:build_ready",
    "exitGateway": "gateways:build_exit_gateway",
    "exitNode": "nodes:build_exit_node",
    "exitValidator": "validators:build_exit",
    "joinNetwork": "presence:build_join_network",
    "leaveMembership": "membership:build_leave",
    "leaveNetwork": "presence:build_leave_network",
    "leaveOffice": "offices:build_leave_office",
    "proposeAffiliation": "validators:build_affiliation_proposal",
    "proposeGatewayPolicy": "@:_gateway_policy",
    "proposeMemberRemoval": "membership:build_member_removal",
    "proposeRuleChange": "rule_changes:build_rule_change",
    "proposeTreasuryGrant": "treasury:build_grant",
    "proposeValidatorPower": "validators:build_power_proposal",
    "proposeValidatorRemoval": "validators:build_removal_proposal",
    "publishStatement": "statements:build_statement",
    "registerChecker": "@:_checker",
    "registerNode": "@:_registration",
    "registerRequester": "operations:build_requester_registration",
    "registerSupplier": "operations:build_supplier_registration",
    "reinstateNode": "nodes:build_reinstate",
    "releaseNodes": "incidents:build_release",
    "renewMembership": "membership:build_renewal",
    "reviewRuleChange": "rule_changes:build_review",
    "revokeCapability": "nodes:build_revoke",
    "rotateKey": "nodes:build_rotate_key",
    "rotateOperatorKey": "operator_keys:build_operator_key_rotation",
    "rotateValidatorKey": "validators:build_rotation",
    "standForOffice": "offices:build_candidacy",
    "stopWorkflow": "incidents:build_stop",
    "suspendNode": "nodes:build_suspend",
    "transferCoins": "transfers:build_transfer",
    "updateProvenance": "@:_provenance_update",
    "voteAsMember": "membership:build_member_vote",
    "voteOnApplication": "admission:build_vote",
    "voteOnCandidate": "offices:build_candidate_vote",
    "voteOnHolder": "offices:build_holder_vote",
    "voteOnRuleChange": "rule_changes:build_change_vote",
    "voteOnTreasuryGrant": "treasury:build_grant_vote",
    "vouchFor": "guests:build_vouch",
    "withdrawApplication": "admission:build_withdrawal_of_application",
    "withdrawVouch": "guests:build_vouch_withdrawal",
}
# What a program sends as part of its work: a running node, gateway, checker or requester, or a validator's application.
AUTOMATIC = frozenset({
    "anchorGatewayLog", "assignCorroboration", "attestChecks", "beaconRound", "commitCalibration", "missedReveal",
    "missedSynthesis", "publishAnswer", "recordCheckpoint", "recordSynthesis", "recordWithdrawal", "registerWorkflow",
    "revealCalibration", "revealChecks", "roleAssignment", "scoreCalibration"})
# Operations that others then name: where their id comes from.
IDS = {"applyMember": "membership:member_application_id", "applyValidator": "admission:application_id",
       "proposeMemberRemoval": "membership:removal_id", "proposeRuleChange": "rule_changes:change_id",
       "proposeTreasuryGrant": "treasury:grant_id", "publishStatement": "statements:statement_id",
       "standForOffice": "offices:candidacy_id"}
# A validators' proposal.
PROPOSALS = frozenset({"proposeAffiliation", "proposeGatewayPolicy", "proposeValidatorPower", "proposeValidatorRemoval",
                       "revokeCapability", "stopWorkflow"})
# The builder decides the vote by whether there is a reason; here the person says it, and the two must agree.
SPOKEN_VOTES = frozenset({"voteAsMember", "voteOnApplication", "voteOnCandidate", "voteOnHolder"})
HEIGHTS = frozenset({"valid_until", "until", "since", "last_change"})
SIGNED_FILE = "dgi-operation"
FIELDS_FILE = "dgi-fields"


class CannotDo(ValueError):
    """Why an operation isn't made or sent."""


# -- builders that need the config of a node ---------------------------------------------------------------------

def _entry(config: str, node_id: str) -> tuple[Any, Any]:
    from .config import build_provider, effective_spec, load_config

    cfg = load_config(Path(config), least=1)
    entry = next((n for n in cfg.nodes if n.spec.node_id == node_id), None)
    if entry is None:
        raise CannotDo(f"{config} names no node {node_id}: it names {', '.join(n.spec.node_id for n in cfg.nodes)}")
    provider = build_provider(entry.spec.model.model_id, entry.spec.model.family, entry.provider)
    return effective_spec(entry.spec, provider, cfg), cfg


def _registration(network_id: str, *, config: str, node_id: str, operator_key: KeyPair, node_key: KeyPair) -> dict[str, Any]:
    """``registerNode``. ``config``: the file that names the node, its model and how it runs, as ``dgi node serve`` reads it."""
    from .operations import build_registration

    return build_registration(network_id, _entry(config, node_id)[0], operator_key, node_key)


def _provenance_update(network_id: str, *, config: str, node_id: str, operator_key: KeyPair,
                       current: dict[str, Any]) -> dict[str, Any]:
    """``updateProvenance``: the node runs from now on as ``config`` says. ``current``: what the ledger says of it now."""
    from .operations import build_provenance_update

    return build_provenance_update(network_id, _entry(config, node_id)[0], operator_key, SimpleNamespace(**current))  # type: ignore[arg-type]


def _checker(network_id: str, *, config: str, checker_id: str, checker_key: KeyPair, operator_id: str,
             operator_key: KeyPair) -> dict[str, Any]:
    """``registerChecker``, for the environment that this machine checks in, with the rules of ``config``."""
    from .config import checker_environment, load_config
    from .operations import build_checker_registration

    return build_checker_registration(network_id, checker_id=checker_id, checker_key=checker_key, operator_id=operator_id,
                                      operator_key=operator_key, environment=checker_environment(load_config(Path(config), least=0)))


def _gateway_policy(network_id: str, *, operator_id: str, operator_key: KeyPair, version: int, gateways: list[dict[str, Any]],
                    limits: dict[str, int], valid_until: int, stop: list[str] | None = None, strict_max_age_ms: int = 10_000,
                    request_window: int = 1_000, notice_ttl: int = 1_000, anchor_interval: int = 100,
                    copies: int | None = None, retention: int | None = None) -> dict[str, Any]:
    """``proposeGatewayPolicy``. Each gateway that the ledger doesn't know yet signs it too, before it is sent: write it with
    ``--out``, and let its operator add its signatures with ``--in FILE --gateway ID OPERATOR-KEY LOG-KEY TLS-KEY --out FILE``."""
    from .gateways import build_gateway_policy

    return build_gateway_policy(
        network_id, operator_id=operator_id, operator_key=operator_key, version=version, gateways=gateways, limits=limits,
        valid_until=valid_until, stop=stop, strict_max_age_ms=strict_max_age_ms, request_window=request_window,
        notice_ttl=notice_ttl, anchor_interval=anchor_interval, copies=copies, retention=retention)


def sign_as_gateway(network_id: str, payload: dict[str, Any], gateway_id: str, keys: tuple[KeyPair, KeyPair, KeyPair]) -> None:
    """Add a new gateway's three signatures to a policy. Its keys must be those that the policy names for it."""
    listed = next((g for g in payload["body"]["gateways"] if g.get("gateway_id") == gateway_id), None)
    if listed is None:
        raise CannotDo(f"the policy lists no gateway {gateway_id}")
    for key, field_, what in zip(keys, ("operator_public_key", "public_key", "tls_public_key"), ("operator's", "log", "TLS")):
        if listed.get(field_) != key.public:
            raise CannotDo(f"the policy names another {what} key for gateway {gateway_id}")
    op, log, tls = keys
    body, purpose = payload["body"], "proposeGatewayPolicy"
    payload["gateway_signatures"][gateway_id] = {
        "operator_signature": op.sign(network_id, f"{purpose}/gateway-operator", body),
        "log_key_signature": log.sign(network_id, f"{purpose}/proof-of-possession", body),
        "tls_key_signature": tls.sign(network_id, f"{purpose}/proof-of-possession", body)}


# -- a command from a builder ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Option:
    name: str  # the builder's parameter
    kind: str  # key, member, int, bool, str, strs or json
    required: bool
    nullable: bool

    @property
    def flag(self) -> str:
        return "--" + self.name.replace("_", "-")


def _named(where: str) -> Callable[..., Any]:
    module, _, name = where.partition(":")
    return globals()[name] if module == "@" else getattr(importlib.import_module(f"{__package__}.{module}"), name)


def builder(operation: str) -> Callable[..., Any]:
    return _named(PERSON[operation])


def _kind(hint: Any) -> tuple[str, bool]:
    parts = typing.get_args(hint) if isinstance(hint, types.UnionType) else (hint,)
    real = [p for p in parts if p is not types.NoneType]
    if tuple[str, ...] in real:  # roles: a list will do
        return "strs", False
    if len(real) != 1:
        raise TypeError(f"no option can be made of {hint}")
    nullable, h = len(real) < len(parts), real[0]
    if h == tuple[str, KeyPair]:
        return "member", nullable
    origin = typing.get_origin(h) or h
    if h == list[str]:
        return "strs", nullable
    kinds = {KeyPair: "key", int: "int", bool: "bool", str: "str", list: "json", dict: "json"}
    return kinds[origin], nullable


def options(operation: str) -> list[Option]:
    fn = builder(operation)
    hints = typing.get_type_hints(fn)
    out = []
    for name, p in list(inspect.signature(fn).parameters.items())[1:]:  # all but the network's id
        kind, nullable = _kind(hints[name])
        out.append(Option(name, kind, p.default is inspect.Parameter.empty, nullable))
    return out


def about(operation: str) -> str:
    return re.sub(r"\s*\(ADR [^)]*\)", "", operation_schema(operation).get("description", "")).strip()


def choices(operation: str, name: str) -> list[str]:
    """The words that a field takes, if it takes only some."""
    field = operation_schema(operation).get("properties", {}).get("body", {}).get("properties", {}).get(name, {})
    return [v for v in field.get("enum") or field.get("items", {}).get("enum") or [] if v is not None]


def file_hash(path: str) -> str:
    return "sha256:" + sha256(Path(path).read_bytes()).hexdigest()


def _json(text: str) -> Any:
    if text.startswith("@"):
        text = Path(text[1:]).read_text(encoding="utf-8")
    return json.loads(text)


def _affiliation(value: Any) -> Any:
    """An application carries a declaration of its own: ``--out`` of ``dgi do declareAffiliation`` wrote it."""
    return value["payload"] if isinstance(value, dict) and value.get("kind") == SIGNED_FILE else value


def parse(option: Option, text: str) -> Any:
    """What the person wrote, as the builder takes it."""
    if option.nullable and text == "none":
        return None
    try:
        if option.kind == "int":
            return int(text)
        if option.kind == "json":
            value = _json(text if text[:1] in "@{[\"" else f"@{text}")
            return _affiliation(value) if option.name == "affiliation" else value
        if option.kind == "strs":
            return [t for t in text.split(",") if t]
        if option.name.endswith("_hash") and text.startswith("@"):
            return file_hash(text[1:])
        return text
    except (OSError, ValueError) as e:
        raise CannotDo(f"{option.flag}: {getattr(e, 'strerror', None) or e}") from None


_HELP = {"key": "file with the key", "member": "an operator of the group, whose key signs too (with --member-key)", "int": "a number",
         "strs": "names, separated by commas", "json": "a file with JSON, or the JSON itself"}


def add_parser(sub: Any, common: Callable[[argparse.ArgumentParser], None]) -> None:
    for operation in sorted(PERSON):
        p = sub.add_parser(operation, help=about(operation), formatter_class=argparse.RawDescriptionHelpFormatter,
                           description=f"{about(operation)}\n\n{inspect.getdoc(builder(operation)) or ''}".replace("``", ""))
        for o in options(operation):
            said = _HELP.get(o.kind) or ("sha256:..., or @FILE for the hash of a file" if o.name.endswith("_hash") else None)
            if o.kind == "bool":
                p.add_argument(o.flag, dest=f"do_{o.name}", action=argparse.BooleanOptionalAction, default=None)
                continue
            if said is None and (words := choices(operation, o.name)):
                said = ", ".join(words)
            elif words := choices(operation, o.name):
                said += f": {', '.join(words)}"
            flags = (o.flag, "--key") if o.name == "operator_key" else (o.flag,)
            p.add_argument(*flags, dest=f"do_{o.name}", metavar=o.kind.upper() if o.kind in ("key", "int", "json") else "NAME", help=said)
            if o.kind == "member":
                p.add_argument("--member-key", dest="do_member_key", metavar="KEY", help="file with that operator's key")
        if operation in SPOKEN_VOTES:
            p.add_argument("--vote", dest="do_spoken_vote", required=False, metavar="VOTE",
                           help="against or withdrawn" if operation == "voteOnHolder" else "yes or no; no needs --reason-code and --evidence-hash")
        if operation == "proposeGatewayPolicy":
            p.add_argument("--gateway", dest="do_gateway", nargs=4, action="append", default=[],
                           metavar=("ID", "OPERATOR-KEY", "LOG-KEY", "TLS-KEY"), help="sign for a new gateway, with its three keys")
        common(p)


def ask_password(path: str) -> Callable[[], str | None]:
    def ask() -> str | None:
        if (word := password_from_env()) is not None:
            return word
        return getpass.getpass(f"Password of {path}: ") if sys.stdin.isatty() else None
    return ask


def unlock(path: str) -> KeyPair:
    return read_key(Path(path), ask_password(path))


def said(operation: str, args: argparse.Namespace) -> dict[str, Any]:
    """The parameters that the person gave, with the keys unlocked."""
    out: dict[str, Any] = {}
    for o in options(operation):
        text = getattr(args, f"do_{o.name}", None)
        if text is None:
            continue
        if o.kind == "key":
            # Where the key isn't at hand, its public part is enough to ask the ledger for the other fields.
            out[o.name] = text if text.startswith(KEY_PREFIX) and args.fields_out is not None else unlock(text)
        elif o.kind == "member":
            if args.do_member_key is None:
                raise CannotDo("--member also needs --member-key")
            out[o.name] = (text, unlock(args.do_member_key))
        else:
            out[o.name] = text if o.kind == "bool" else parse(o, text)
    return out


def public(given: dict[str, Any]) -> dict[str, Any]:
    """What was given, as it can be asked about or written down: of a key, its public part alone."""
    return {k: v.public if isinstance(v, KeyPair) else v for k, v in given.items() if not isinstance(v, tuple)}


def lacking(operation: str, given: dict[str, Any]) -> list[str]:
    return [o.flag for o in options(operation) if o.required and o.name not in given]


def build(operation: str, network_id: str, given: dict[str, Any], vote: str | None = None) -> dict[str, Any]:
    """The signed operation, which the schema accepts."""
    if missing := lacking(operation, given):
        raise CannotDo(f"{operation} also needs {', '.join(missing)}")
    if operation in SPOKEN_VOTES and vote is None:
        raise CannotDo(f"{operation} also needs --vote")
    try:
        payload = builder(operation)(network_id, **given)
        if operation in SPOKEN_VOTES and payload["body"]["vote"] != vote:
            raise CannotDo(f"the vote is {payload['body']['vote']}, not {vote}: a vote against something gives a reason "
                           "(--reason-code and --evidence-hash), and no other does")
        validate_operation(operation, payload)
    except CannotDo:
        raise
    except (SchemaError, ValueError, TypeError, KeyError, AttributeError) as e:
        raise CannotDo(f"{operation}: {_one_line(e)}") from None
    return payload


def _one_line(e: Exception) -> str:
    return f"it also needs {e}" if isinstance(e, KeyError) else "; ".join(line.strip() for line in str(e).splitlines())


# -- what the person sees ---------------------------------------------------------------------------------------

def _flat(name: str, value: Any) -> list[tuple[str, Any]]:
    if isinstance(value, dict) and value:
        return [row for k in sorted(value) for row in _flat(f"{name}.{k}" if name else str(k), value[k])]
    if isinstance(value, list) and value and any(isinstance(v, (dict, list)) for v in value):
        return [row for i, v in enumerate(value) for row in _flat(f"{name}[{i}]", v)]
    return [(name, value)]


def span(ms: float) -> str:
    s = ms / 1000
    for unit, n in (("days", 86_400), ("hours", 3_600), ("minutes", 60)):
        if s >= 2 * n:
            return f"about {s / n:.0f} {unit}"
    return f"about {s:.0f} seconds"


def _meaning(name: str, value: Any, height: int | None, block_ms: float | None) -> str:
    last = name.rsplit(".", 1)[-1]
    if last in HEIGHTS and isinstance(value, int) and height is not None and block_ms is not None and last in ("valid_until", "until"):
        ahead = value - height
        return f"  (a height, {span(abs(ahead) * block_ms)} {'from now' if ahead >= 0 else 'ago'})"
    if last == "amount" and isinstance(value, int):
        return f"  (= {value / 1_000_000:,.6f} coins)"
    return "  (a height)" if last in HEIGHTS and isinstance(value, int) else ""


def _text(value: Any) -> str:
    """JSON, but for plain words: nothing in a field can draw on the terminal."""
    if isinstance(value, str) and re.fullmatch(r"[\x21-\x7e]+( [\x21-\x7e]+)*", value):
        return value
    return json.dumps(value)


def describe(operation: str, network_id: str, payload: dict[str, Any], height: int | None = None,
             block_ms: float | None = None) -> str:
    """Every field that is signed, in words where there are any."""
    body = payload.get("body", payload)
    rows = _flat("", {k: v for k, v in body.items() if k != "network_id"})
    wide = min(max((len(n) for n, _ in rows), default=0), 44)
    lines = [f"{operation}: {about(operation)}", f"On network {_text(network_id)}:", ""]
    lines += [f"  {n:<{wide}}  {_text(v)}{_meaning(n, v, height, block_ms)}" for n, v in rows]
    signed = sorted(k for k in payload if k.endswith("signature")) + [
        f"gateway {g}" for g in sorted(payload.get("gateway_signatures", {}))]
    return "\n".join([*lines, "", f"Signed: {', '.join(signed)}"])


def made_id(operation: str, payload: dict[str, Any]) -> str | None:
    """The id by which others name what this starts."""
    body = payload["body"]
    if operation in IDS:
        return _named(IDS[operation])(body)
    if operation in PROPOSALS or body.get("authority") == "validators":
        from .validators import proposal_id

        return proposal_id(operation, body)
    return None


# -- files and the node -----------------------------------------------------------------------------------------

def write_signed(path: Path, network_id: str, operation: str, payload: dict[str, Any]) -> None:
    _write(path, {"kind": SIGNED_FILE, "version": 1, "network_id": network_id, "operation": operation, "payload": payload})


def _write(path: Path, doc: dict[str, Any]) -> None:
    try:
        path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    except OSError as e:
        raise CannotDo(f"{path}: {e.strerror}") from None


def _read(path: Path, kind: str) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise CannotDo(f"{path}: {getattr(e, 'strerror', None) or 'not JSON'}") from None
    want = {"kind", "version", "network_id", "operation", "payload" if kind == SIGNED_FILE else "fields"}
    if not isinstance(doc, dict) or set(doc) != want or doc["kind"] != kind or doc["version"] != 1 \
            or doc["operation"] not in PERSON or not isinstance(doc["network_id"], str):
        raise CannotDo(f"{path} isn't a file that dgi do wrote with {'--out' if kind == SIGNED_FILE else '--fields-out'}")
    return doc


def read_signed(path: Path) -> dict[str, Any]:
    return _read(path, SIGNED_FILE)


class OwnNode:
    """The operator's own node, by its RPC address."""

    def __init__(self, address: str) -> None:
        from .cometbft.net import FullNode

        self.address, self.rpc = address, FullNode(address)
        try:
            status = self.rpc.rpc(0, "status")
        except (OSError, RuntimeError, ValueError) as e:
            raise CannotDo(f"no node answers at {address} ({e}): start it, name it with --node, or make the operation "
                           "without one (--offline)") from None
        self.network_id = status["node_info"]["network"]
        self.height = int(status["sync_info"]["latest_block_height"])
        if status["sync_info"]["catching_up"]:
            raise CannotDo(f"the node at {address} is still catching up, at height {self.height}: what it says is old")

    def ask(self, path: str, data: Any) -> Any:
        return self.rpc.ask(path, data)

    def block_ms(self) -> float | None:
        """How long a block takes here, by the last hundred."""
        low = max(self.height - 100, 1)
        if low == self.height:
            return None
        try:
            return (self.rpc.block(self.height)["time_ms"] - self.rpc.block(low)["time_ms"]) / (self.height - low)
        except (OSError, RuntimeError, ValueError, KeyError):  # a node that keeps few blocks
            return None

    def send(self, tx: str, timeout: float) -> tuple[int, int, str]:
        """Until it is in a block: its height, the ledger's code and what it says."""
        if (found := self.rpc.outcome(tx)) is not None:  # sent before, and in a block meanwhile
            return found
        answer = self.rpc.broadcast(tx, 0)
        if isinstance(answer, str):
            raise CannotDo(f"the node didn't take it: {answer}. It may still have arrived: send the same file again to find out")
        if answer[0]:
            raise CannotDo(f"the node refused it: {answer[1]}")
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if (found := self.rpc.outcome(tx)) is not None:
                return found
            time.sleep(0.3)
        raise CannotDo(f"the node took it, and it is in no block after {timeout:.0f} s. It may still get into one: send the same file "
                       "again later to find out")


def main(args: argparse.Namespace) -> int:
    try:
        return _main(args)
    except (CannotDo, KeyFileError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except ModuleNotFoundError as e:
        print(f"error: {e}: install the cometbft extra (pip install -e '.[cometbft]')", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nnothing was sent", file=sys.stderr)
        return 1


def _main(args: argparse.Namespace) -> int:
    from .orderer import encode_operation

    operation, node, network_id = args.operation, None, None
    if args.in_file is not None:
        doc = read_signed(Path(args.in_file))
        if operation not in (None, doc["operation"]):
            raise CannotDo(f"{args.in_file} holds {doc['operation']}, not {operation}")
        if operation is not None and public_fields(operation, args):
            raise CannotDo("--in sends what the file holds: no field can be changed any more")
        operation, network_id, payload = doc["operation"], doc["network_id"], doc["payload"]
    elif operation is None:
        raise CannotDo("name an operation, or a file with one (--in); dgi do --help lists them")
    if not args.offline:
        node = OwnNode(args.node)
        if network_id not in (None, node.network_id):
            raise CannotDo(f"{args.in_file} is for network {network_id}, and the node is on {node.network_id}")
        network_id = node.network_id
    if args.in_file is None:
        given = {}
        if args.fields is not None:
            doc = _read(Path(args.fields), FIELDS_FILE)
            if doc["operation"] != operation or network_id not in (None, doc["network_id"]):
                raise CannotDo(f"{args.fields} is for {doc['operation']} on network {doc['network_id']}")
            network_id, given = doc["network_id"], dict(doc["fields"])
        given |= said(operation, args)
        vote = given.pop("spoken_vote", None) if getattr(args, "do_spoken_vote", None) is None else args.do_spoken_vote
        given.pop("spoken_vote", None)
        network_id = network_id or args.network_id
        if network_id is None:
            raise CannotDo("without a node, --network-id names the network")
        if node is not None:
            known = node.ask("/operation", {"operation": operation, "said": public(given)})
            given |= {o.name: known[o.name] for o in options(operation) if o.name in known}
        if args.fields_out is not None:
            keys = {o.name for o in options(operation) if o.kind in ("key", "member")}
            _write(Path(args.fields_out), {"kind": FIELDS_FILE, "version": 1, "network_id": network_id, "operation": operation, "fields": {
                **{k: v for k, v in public(given).items() if k not in keys}, **({"spoken_vote": vote} if vote else {})}})
            left = [f for f in lacking(operation, given) if f not in {"--" + k.replace("_", "-") for k in keys}]
            print(f"wrote {args.fields_out}" + (f"; still needed: {', '.join(left)}" if left else ""))
            return 0
        payload = build(operation, network_id, given, vote)
    for gateway_id, *files in getattr(args, "do_gateway", []):
        sign_as_gateway(network_id, payload, gateway_id, tuple(unlock(f) for f in files))  # type: ignore[arg-type]
    print(describe(operation, network_id, payload, node and node.height, node and node.block_ms()))
    if args.offline and args.out is None:
        raise CannotDo("without a node it can only be written: name a file with --out")
    if not args.yes:
        if not sys.stdin.isatty():
            raise CannotDo("nobody is there to say yes: --yes says it")
        print(f"\n{'Write' if args.out else 'Send'} this? Type yes: ", end="", flush=True)
        if input().strip().lower() != "yes":
            print("nothing was sent")
            return 1
    if args.out is not None:
        write_signed(Path(args.out), network_id, operation, payload)
        print(f"\nwrote {args.out}: whoever has the file can send it, with dgi do --in {args.out}")
        return 0
    try:
        validate_operation(operation, payload)
    except SchemaError as e:
        raise CannotDo(f"{operation}: {_one_line(e)}") from None
    assert node is not None
    height, code, log = node.send(encode_operation(network_id, operation, payload), args.wait)
    if code:
        raise CannotDo(f"refused in block {height}: {log or f'code {code}'}")
    print(f"\ndone, in block {height}")
    if (made := made_id(operation, payload)) is not None:
        print(f"Others name it by its id: {made}")
    return 0


def public_fields(operation: str, args: argparse.Namespace) -> bool:
    return any(getattr(args, f"do_{o.name}", None) is not None for o in options(operation))
