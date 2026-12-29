"""Gateways on the ledger (ADR 0011 §3.1): which exist, what they enforce, and how far their logs reach.

Three operations. ``proposeGatewayPolicy`` carries a whole policy, applied once validators with more than two
thirds of the power approve it (:mod:`dgi.validators`). ``exitGateway`` stops a gateway, by its operator.
``anchorGatewayLog`` records the head of a gateway's log. What a gateway does with them is in :mod:`dgi.gateway`.

A policy approved in block h governs the grants valid from h + 1. It stays in the state while a workflow in
the state has a grant issued under it, so whoever knows a grant can look up its policy.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from .affiliations import owner_of, owners
from .canonical import hash_value
from .keys import KeyPair, decode_public_key, verify
from .rules import _IDENTIFIER

if TYPE_CHECKING:  # pragma: no cover
    from .registry import RegistryState
    from .state import WorkflowState

GATEWAY_POLICY = "gatewayPolicy"  # the proposal's kind
MAX_GATEWAYS = 16
MAX_NUMBER = 1_000_000_000  # no limit or window is above this
# The actions a policy limits. A gateway takes the last one once requesters read through it (ADR 0011 §3.2).
LIMITED_ACTIONS = ("call_model", "read_artifact", "write_artifact", "collect_artifact")
WINDOWS = ("strict_max_age_ms", "request_window", "notice_ttl", "anchor_interval")
_GATEWAY_FIELDS = {"gateway_id", "operator_id", "operator_public_key", "public_key", "tls_public_key", "address"}
_POLICY_FIELDS = {"gateways", "limits", *WINDOWS}
COPIES = "copies"  # how many gateways store each contribution (ADR 0013 §3.1 item 1); a policy may leave it out
RETENTION = "retention"  # heights an artifact is kept after its workflow ended (ADR 0013 §3.2 item 11); or for good
STORE_PURPOSE = "storeArtifact"
_SIGNATURES = {"operator_signature", "log_key_signature", "tls_key_signature"}
_HASH = re.compile(r"^sha256:[0-9a-f]{64}\Z")
# A host name or an IPv4 address, or an IPv6 address in brackets; and a port.
_ADDRESS = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?|\[[0-9A-Fa-f:.]{2,45}\]):([1-9][0-9]{0,4})\Z")


def _error(message: str) -> Exception:
    from .registry import RegistryError

    return RegistryError(message)


def _int(value: Any, low: int = 1, high: int = MAX_NUMBER) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


# -- operations: builders ------------------------------------------------------------------------------

def gateway_entry(gateway_id: str, *, operator_id: str, operator_key: str, log_key: str, tls_key: str,
                  address: str) -> dict[str, Any]:
    """One gateway of a policy. All keys are public."""
    return {"gateway_id": gateway_id, "operator_id": operator_id, "operator_public_key": operator_key,
            "public_key": log_key, "tls_public_key": tls_key, "address": address}


def build_gateway_policy(network_id: str, *, operator_id: str, operator_key: KeyPair, version: int,
                         gateways: list[dict[str, Any]], limits: dict[str, int], valid_until: int,
                         new: dict[str, tuple[KeyPair, KeyPair, KeyPair]] | None = None,
                         stop: list[str] | None = None, strict_max_age_ms: int = 10_000, request_window: int = 1_000,
                         notice_ttl: int = 1_000, anchor_interval: int = 100, copies: int | None = None,
                         retention: int | None = None) -> dict[str, Any]:
    """``proposeGatewayPolicy``. ``new``: for each gateway the ledger does not know yet, its operator's key, its
    log key and its TLS key, which all sign the proposal."""
    body = {"network_id": network_id, "operator_id": operator_id, "version": version, "valid_until": valid_until,
            "stop": list(stop or []), "gateways": gateways, "limits": limits, "strict_max_age_ms": strict_max_age_ms,
            "request_window": request_window, "notice_ttl": notice_ttl, "anchor_interval": anchor_interval}
    if copies is not None:
        body[COPIES] = copies
    if retention is not None:
        body[RETENTION] = retention
    purpose = "proposeGatewayPolicy"
    return {"body": body, "operator_signature": operator_key.sign(network_id, purpose, body),
            "gateway_signatures": {gid: {
                "operator_signature": op.sign(network_id, f"{purpose}/gateway-operator", body),
                "log_key_signature": log.sign(network_id, f"{purpose}/proof-of-possession", body),
                "tls_key_signature": tls.sign(network_id, f"{purpose}/proof-of-possession", body)}
                for gid, (op, log, tls) in (new or {}).items()}}


def build_exit_gateway(network_id: str, *, gateway_id: str, operator_id: str, operator_key: KeyPair) -> dict[str, Any]:
    """``exitGateway``: the gateway's operator stops it, for good."""
    body = {"network_id": network_id, "gateway_id": gateway_id, "operator_id": operator_id}
    return {"body": body, "operator_signature": operator_key.sign(network_id, "exitGateway", body)}


def build_anchor(network_id: str, *, gateway_id: str, seq: int, head: str, key: KeyPair) -> dict[str, Any]:
    """``anchorGatewayLog``: event ``seq`` of the gateway's log has hash ``head``."""
    body = {"network_id": network_id, "gateway_id": gateway_id, "seq": seq, "head": head}
    return {"body": body, "signature": key.sign(network_id, "anchorGatewayLog", body)}


def storage_receipt(network_id: str, *, gateway_id: str, workflow_id: str, grant_id: str, content_hash: str,
                    size: int) -> dict[str, Any]:
    """What a gateway signs with its log key once it has stored what was written under a grant (ADR 0013 §3.1
    item 2)."""
    return {"network_id": network_id, "gateway_id": gateway_id, "workflow_id": workflow_id, "grant_id": grant_id,
            "content_hash": content_hash, "size": size}


# -- queries, for gateways and reconciliation too -----------------------------------------------------------
# They iterate rather than index: a read by key would mark the entry as changed (dgi.statetree).

def current_version(state: RegistryState) -> int:
    """The version of the policy in force for new grants; 0: none yet."""
    return max(state.gateway_policies, default=0)


def policy_version_at(state: RegistryState, height: int) -> int | None:
    """The version that governs a grant valid from ``height``. None: issued before the first policy."""
    return max((v for v, p in state.gateway_policies.items() if p["from"] <= height), default=None)


def policy_of(state: RegistryState, version: int) -> dict[str, Any]:
    return next(p["policy"] for v, p in state.gateway_policies.items() if v == version)


def current_policy(state: RegistryState) -> dict[str, Any] | None:
    version = current_version(state)
    return policy_of(state, version) if version else None


def gateway_of(state: RegistryState, gateway_id: Any) -> dict[str, Any] | None:
    return next((g for gid, g in state.gateways.items() if gid == gateway_id), None)


def policy_at(state: RegistryState, height: int) -> dict[str, Any] | None:
    """The policy that governs a grant valid from ``height``."""
    version = policy_version_at(state, height)
    return None if version is None else policy_of(state, version)


def copies_needed(state: RegistryState, grant: dict[str, Any]) -> int:
    """From how many gateways, each of another operator, a contribution under ``grant`` carries receipts: as many as
    its policy asks for, or as its operators whose gateways haven't all been stopped, and never none. Operators of
    one group are one (ADR 0014 §3.1 item 3). 0: its policy asks for no copies, or it has none (ADR 0013 §3.1
    item 3)."""
    policy = policy_at(state, grant["constraints"]["valid_from"])
    return 0 if policy is None or COPIES not in policy else copies_asked(state, policy)


def copies_asked(state: RegistryState, policy: dict[str, Any]) -> int:
    """:func:`copies_needed` under ``policy``; one gateway must be there to write to even where it asks for no
    copies."""
    left = {owner_of(state, g["operator_id"]) for g in policy["gateways"]
            if gateway_of(state, g["gateway_id"])["stopped_at"] is None}
    return max(1, min(policy.get(COPIES, 1), len(left)))


class GatewayRules:
    """The gateway operations (mixed into the state machine)."""

    state: RegistryState
    network_id: str

    # -- checks -----------------------------------------------------------------------------------------
    def not_a_gateway_key(self, *keys: str) -> None:
        """A key a gateway has held is used for nothing else, ever (ADR 0011 §3.1 item 1)."""
        for key in keys:
            if key in self.state.gateway_keys:
                raise _error("this key is a gateway's: it is used for nothing else (ADR 0011 §3.1 item 1)")

    def runs_no_gateway(self, operator_id: str) -> None:
        if any(g["operator_id"] == operator_id for g in self.state.gateways.values()):
            raise _error(f"operator {operator_id} has a gateway: it runs no nodes (ADR 0011 §3.1 item 7)")

    def _gateway_body(self, payload: Any, keys: set[str], sigs: set[str], what: str) -> dict[str, Any]:
        body = payload.get("body") if isinstance(payload, dict) else None
        if not isinstance(body, dict) or set(payload) != {"body"} | sigs or set(body) != keys:
            raise _error(f"malformed {what}")
        if body["network_id"] != self.network_id:
            raise _error(f"{what} for a different network")
        return body

    def _check_policy_form(self, body: dict[str, Any]) -> None:
        listed = body["gateways"]
        if not isinstance(listed, list) or not 1 <= len(listed) <= MAX_GATEWAYS:
            raise _error(f"a policy lists from 1 to {MAX_GATEWAYS} gateways (ADR 0011 §3.1 item 1)")
        keys: list[str] = []
        for g in listed:
            if not isinstance(g, dict) or set(g) != _GATEWAY_FIELDS or not all(isinstance(v, str) for v in g.values()):
                raise _error("malformed gateway in the policy")
            if not _IDENTIFIER.match(g["gateway_id"]) or not _IDENTIFIER.match(g["operator_id"]):
                raise _error("gateway_id and operator_id are identifiers")
            address = _ADDRESS.match(g["address"])
            if address is None or int(address.group(1)) > 65535:
                raise _error("a gateway's address is host:port")
            for name in ("operator_public_key", "public_key", "tls_public_key"):
                try:
                    decode_public_key(g[name])
                except ValueError as e:
                    raise _error(f"{name} is not an Ed25519 public key") from e
            keys += [g["public_key"], g["tls_public_key"]]
        ids = [g["gateway_id"] for g in listed]
        operator_keys = {g["operator_public_key"] for g in listed}
        if len(set(ids)) != len(ids) or len(set(keys)) != len(keys) or operator_keys & set(keys):
            raise _error("each gateway is listed once, with a log key and a TLS key of its own")
        of_operator: dict[str, str] = {}
        if any(of_operator.setdefault(g["operator_id"], g["operator_public_key"]) != g["operator_public_key"]
               for g in listed):
            raise _error("an operator is listed with two keys")
        limits = body["limits"]
        if not isinstance(limits, dict) or set(limits) != set(LIMITED_ACTIONS):
            raise _error(f"a policy sets a limit for each of {', '.join(LIMITED_ACTIONS)}")
        for action, limit in limits.items():
            if not _int(limit, len(listed)):
                raise _error(f"the limit of {action} is at least the number of gateways, so that none has a share of "
                             "zero (ADR 0011 §3.1 item 1)")
        for name in WINDOWS:
            if not _int(body[name]):
                raise _error(f"{name} must be a positive integer, at most {MAX_NUMBER}")
        if COPIES in body and not _int(body[COPIES], 1, len(owners(self.state, of_operator))):
            raise _error("copies is from 1 to the number of operators among the gateways, those of one group counting "
                         "as one (ADR 0013 §3.1 item 1, ADR 0014 §3.1 item 3)")
        self._retention_fits(body)
        stop = body["stop"]
        if not isinstance(stop, list) or not all(isinstance(s, str) for s in stop) or len(set(stop)) != len(stop) \
                or set(stop) & set(ids):
            raise _error("stop lists gateways to stop, once each, and none that the policy keeps")

    def _retention_fits(self, body: dict[str, Any]) -> None:
        """No longer than the ledger keeps the workflow: once it is gone from the state, the retention has passed. Asked
        again when the policy has passed: the ledger may keep them less long by then (ADR 0016)."""
        kept = self.params.workflow_retention  # type: ignore[attr-defined]
        if RETENTION in body and not _int(body[RETENTION], 1, kept):
            raise _error(f"retention is from 1 to {kept} heights, as long as the ledger keeps a finished workflow "
                         "(ADR 0013 §3.2 item 11)")

    def _new_gateways(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        """The listed gateways the ledger does not know. Raises if the list breaks a rule in the state as it is:
        asked when the policy is proposed, and again when it has passed."""
        state = self.state
        new = []
        for g in body["gateways"]:
            known = gateway_of(state, g["gateway_id"])
            if known is None:
                new.append(g)
                continue
            if known["stopped_at"] is not None:
                raise _error(f"gateway {g['gateway_id']} has been stopped: that is final (ADR 0011 §3.1 item 3)")
            if any(known[k] != g[k] for k in ("operator_id", "public_key", "tls_public_key")):
                raise _error(f"gateway {g['gateway_id']} has another operator or key: a gateway that changes one is a "
                             "new gateway (ADR 0011 §3.1 item 1)")
        for g in body["gateways"]:
            op, okey = g["operator_id"], g["operator_public_key"]
            if state.operators.get(op, okey) != okey or self.checker_operators.get(op, okey) != okey:  # type: ignore[attr-defined]
                raise _error(f"operator {op} is bound to a different key")
            if okey in state.gateway_keys:
                raise _error("an operator's key is a gateway's key (ADR 0011 §3.1 item 1)")
            if self.is_away(op):  # type: ignore[attr-defined]
                raise _error(f"operator {op} has left the network: it runs no gateway (ADR 0017 §3.1 item 1)")
        if new:
            taken = self._other_keys()  # type: ignore[attr-defined]  (every other kind, gateways' too)
            for g in new:
                for key in (g["public_key"], g["tls_public_key"]):
                    if key in taken:
                        raise _error("a gateway's keys are used for nothing else, before or after "
                                     "(ADR 0011 §3.1 item 1)")
                    self._not_a_validator_key(key)  # type: ignore[attr-defined]
                self._not_a_validator_key(g["operator_public_key"])  # type: ignore[attr-defined]
                self.not_a_node_key(g["operator_public_key"])  # type: ignore[attr-defined]
        # A gateway can read a hypothesis before the review: neither its operator nor its operator's group runs nodes.
        theirs = owners(state, (g["operator_id"] for g in body["gateways"]))
        for rec in state.nodes.values():
            if rec.status != "Exited" and owner_of(state, rec.operator_id) in theirs:
                raise _error(f"operator {rec.operator_id} runs node {rec.node_id}: a gateway's operator runs no "
                             "nodes, nor does another of its group (ADR 0011 §3.1 item 7, ADR 0014 §3.1 item 3)")
        for gid in body["stop"]:
            if gateway_of(state, gid) is None:
                raise _error(f"no gateway {gid} to stop")
        return new

    def _next_version(self, version: Any) -> None:
        current = current_version(self.state)
        if not _int(version) or version != current + 1:
            raise _error(f"the gateway policy is at version {current}: the next is version {current + 1}")

    # -- the operations ----------------------------------------------------------------------------------
    def _validate_gateway_policy(self, payload: Any):
        asked = payload.get("body") if isinstance(payload, dict) else None
        optional = {COPIES, RETENTION} & set(asked) if isinstance(asked, dict) else set()
        body = self._gateway_body(payload, {"network_id", "operator_id", "version", "valid_until", "stop"} | _POLICY_FIELDS
                                  | optional, {"operator_signature", "gateway_signatures"}, "gateway policy")
        op = self._validators_operator(body, payload, "proposeGatewayPolicy")  # type: ignore[attr-defined]
        self._check_policy_form(body)
        self._next_version(body["version"])
        self._valid_until(body["valid_until"])  # type: ignore[attr-defined]
        new = self._new_gateways(body)
        signatures = payload["gateway_signatures"]
        if not isinstance(signatures, dict) or set(signatures) != {g["gateway_id"] for g in new}:
            raise _error("each gateway new to the ledger signs the policy, and no other (ADR 0011 §3.1 item 1)")
        for g in new:
            s = signatures[g["gateway_id"]]
            if not isinstance(s, dict) or set(s) != _SIGNATURES:
                raise _error("malformed gateway signatures")
            for key, purpose, name in (("operator_public_key", "gateway-operator", "operator_signature"),
                                       ("public_key", "proof-of-possession", "log_key_signature"),
                                       ("tls_public_key", "proof-of-possession", "tls_key_signature")):
                if not verify(g[key], self.network_id, f"proposeGatewayPolicy/{purpose}", body, s[name]):
                    raise _error(f"gateway {g['gateway_id']}: invalid {name}")
        subject = f"gatewayPolicy:{op}"
        self._one_open(op)  # type: ignore[attr-defined]
        return self._open_proposal("proposeGatewayPolicy", body, {  # type: ignore[attr-defined]
            "kind": GATEWAY_POLICY, "subject": subject, "operator_id": op, "policy": body})

    def _apply_gateway_policy(self, prop: dict[str, Any], height: int) -> None:
        """Apply an approved policy if it still meets the rules; otherwise it is dropped, as any proposal is."""
        from .registry import RegistryError

        state, body = self.state, prop["policy"]
        try:
            self._next_version(body["version"])
            self._retention_fits(body)
            new = self._new_gateways(body)
        except RegistryError:
            return
        for g in new:
            state.operators.setdefault(g["operator_id"], g["operator_public_key"])
            state.gateways[g["gateway_id"]] = {
                "operator_id": g["operator_id"], "public_key": g["public_key"], "tls_public_key": g["tls_public_key"],
                "stopped_at": None, "anchor": None}
            state.gateway_keys[g["public_key"]] = state.gateway_keys[g["tls_public_key"]] = g["gateway_id"]
        for gid in body["stop"]:
            self._stop_gateway(gid, height)
        state.gateway_policies[body["version"]] = {"from": height + 1, "policy": {
            k: body[k] for k in sorted(_POLICY_FIELDS | {COPIES, RETENTION}) if k in body}}
        state.authorization_epoch += 1
        self._drop_policies()

    def _stop_gateway(self, gateway_id: str, height: int) -> None:
        record = self.state.gateways[gateway_id]
        if record["stopped_at"] is None:  # its operator may have stopped it since the policy was proposed
            self.state.gateways[gateway_id] = {**record, "stopped_at": height}

    def _validate_exit_gateway(self, payload: Any):
        body = self._gateway_body(payload, {"network_id", "gateway_id", "operator_id"}, {"operator_signature"},
                                  "gateway exit")
        gid = body["gateway_id"]
        record = gateway_of(self.state, gid)
        if record is None:
            raise _error(f"no gateway {gid}")
        if body["operator_id"] != record["operator_id"]:
            raise _error(f"gateway {gid} is operator {record['operator_id']}'s: only its operator stops it")
        if not verify(self.state.operators[record["operator_id"]], self.network_id, "exitGateway", body,
                      payload["operator_signature"]):
            raise _error("invalid operator signature")
        if record["stopped_at"] is not None:
            raise _error(f"gateway {gid} has been stopped already")

        def commit() -> None:
            self._stop_gateway(gid, self._exec_height())  # type: ignore[attr-defined]
            self.state.authorization_epoch += 1
        return commit

    def _validate_anchor(self, payload: Any):
        body = self._gateway_body(payload, {"network_id", "gateway_id", "seq", "head"}, {"signature"}, "log anchor")
        gid, height = body["gateway_id"], self._exec_height()  # type: ignore[attr-defined]
        record = gateway_of(self.state, gid)
        if record is None:
            raise _error(f"no gateway {gid}")
        if not verify(record["public_key"], self.network_id, "anchorGatewayLog", body, payload["signature"]):
            raise _error("invalid gateway signature: an anchor is signed with the log key")
        if record["stopped_at"] is not None:
            raise _error(f"gateway {gid} has been stopped: its log is anchored no more")
        if not any(g["gateway_id"] == gid for p in self.state.gateway_policies.values() for g in p["policy"]["gateways"]):
            raise _error(f"gateway {gid} is in no policy that still governs a grant")
        if not isinstance(body["head"], str) or not _HASH.match(body["head"]):
            raise _error("head is a sha256 hash")
        last = record["anchor"]
        if not _int(body["seq"], 1, 2 ** 53 - 1) or last is not None and body["seq"] <= last["seq"]:
            raise _error("an anchor's seq is above the last one's")
        interval = policy_of(self.state, current_version(self.state))["anchor_interval"]
        if last is not None and height < last["height"] + interval:
            raise _error(f"gateway {gid} anchored at height {last['height']}: the next is {interval} heights later")

        def commit() -> None:
            self.state.gateways[gid] = {**self.state.gateways[gid],
                                        "anchor": {"seq": body["seq"], "head": body["head"], "height": height}}
        return commit

    # -- receipts of what is stored (ADR 0013 §3.1 item 3) ---------------------------------------------------
    def check_storage(self, grant: dict[str, Any], cp: dict[str, Any]) -> None:
        """A contribution carries receipts exactly when its policy asks for copies: enough of them, each by a gateway
        of the policy that hasn't been stopped, and no two by gateways of one operator."""
        state, storage = self.state, cp.get("storage")
        needed = copies_needed(state, grant)
        if not needed:
            if storage is not None:
                raise _error("the grant's policy asks for no copies: the checkpoint carries no storage receipts "
                             "(ADR 0013 §3.1 item 3)")
            return
        receipts = {} if storage is None else storage["receipts"]
        if len(receipts) < needed:
            raise _error(f"the contribution carries {len(receipts)} storage receipts, and its policy asks for {needed} "
                         "(ADR 0013 §3.1 item 3)")
        policy = policy_at(state, grant["constraints"]["valid_from"])
        listed = {g["gateway_id"]: g for g in policy["gateways"]}  # type: ignore[index]
        operators = set()
        for gid, signature in receipts.items():
            if gid not in listed:
                raise _error(f"gateway {gid} is not in the grant's policy")
            if gateway_of(state, gid)["stopped_at"] is not None:  # type: ignore[index]
                raise _error(f"gateway {gid} has been stopped: its receipts are taken no more")
            operators.add(owner_of(state, listed[gid]["operator_id"]))
            body = storage_receipt(self.network_id, gateway_id=gid, workflow_id=cp["workflow"]["workflow_id"],
                                   grant_id=grant["grant_id"], content_hash=cp["artifact"]["content_hash"],
                                   size=storage["size"])  # type: ignore[index]
            if not verify(listed[gid]["public_key"], self.network_id, STORE_PURPOSE, body, signature):
                raise _error(f"invalid storage receipt from gateway {gid}")
        if len(operators) != len(receipts):
            raise _error("two storage receipts are from gateways of one operator, or of one group")

    # -- how long a policy stays (§3.1 item 2) ---------------------------------------------------------------
    def _policy_used(self, grants: list[dict[str, Any]]) -> None:
        """Count grants just issued under the policy that governs them."""
        for g in grants:
            version = policy_version_at(self.state, g["constraints"]["valid_from"])
            if version is not None:
                self.state.gateway_policy_grants[version] = self.state.gateway_policy_grants.get(version, 0) + 1

    def _policy_released(self, wf: WorkflowState) -> None:
        """A workflow leaves the state, and its grants with it."""
        uses, released = self.state.gateway_policy_grants, False
        for g in wf.grants.values():
            version = policy_version_at(self.state, g["constraints"]["valid_from"])
            if version is None:
                continue
            uses[version] = uses[version] - 1
            if uses[version] == 0:
                del uses[version]
                released = True
        if released:
            self._drop_policies()

    def _drop_policies(self) -> None:
        current = current_version(self.state)
        for version in sorted(self.state.gateway_policies):
            if version != current and version not in self.state.gateway_policy_grants:
                del self.state.gateway_policies[version]

    def check_gateways(self) -> None:
        """For ``check_indexes``: what the gateway collections say of each other and of the workflows."""
        state = self.state
        counts: dict[int, int] = {}
        for wf in state.workflows.values():
            for g in wf.grants.values():
                version = policy_version_at(state, g["constraints"]["valid_from"])
                if version is not None:
                    counts[version] = counts.get(version, 0) + 1
        if counts != dict(state.gateway_policy_grants):
            raise RuntimeError("gateway_policy_grants differs from the grants it counts")
        if any(v != current_version(state) and v not in counts for v in state.gateway_policies):
            raise RuntimeError("a replaced gateway policy with no grant is still in the state")
        keys = {k: gid for gid, g in state.gateways.items() for k in (g["public_key"], g["tls_public_key"])}
        if keys != dict(state.gateway_keys):
            raise RuntimeError("gateway_keys differs from the gateways it indexes")

    def _gateway_handlers(self) -> dict[str, Any]:
        return {
            "proposeGatewayPolicy": self._validate_gateway_policy,
            "exitGateway": self._validate_exit_gateway,
            "anchorGatewayLog": self._validate_anchor,
        }


def ledger_policy_hash(network_id: str, version: int, policy: dict[str, Any]) -> str:
    """The hash a gateway's decisions name a policy of the ledger by."""
    return hash_value({"network_id": network_id, "version": version, "policy": policy})
