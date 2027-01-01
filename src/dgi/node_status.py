"""Whether one's own node, or its operator, needs anything (ADR 0020 §3.1 item 4): :func:`look` asks the node, and :func:`needs`
says what of it its operator should act on. Nothing is sent anywhere."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import versions
from .do import span
from .keys import KEY_PREFIX
from .validators import address_of

RPC = "http://127.0.0.1:26657"
LAST = 20  # how many of the last blocks are looked at for this validator's votes
LOW_DISK = 10 * 2**30
SOON = 0.15  # the last part of a term, in which its end is near


def look(rpc: Any, operator: str | None, home: Path | None, now_ms: int) -> dict[str, Any]:
    """What a node says of itself, its disk and its operator."""
    status = rpc.rpc(0, "status")
    height = int(status["sync_info"]["latest_block_height"])
    facts: dict[str, Any] = {
        "network_id": status["node_info"]["network"], "height": height, "catching_up": status["sync_info"]["catching_up"],
        "peers": int(rpc.rpc(0, "net_info")["n_peers"]), "now_ms": now_ms, "block_ms": None, "last_block_ms": None,
        "signed": None, "disk_free": None, **rpc.ask("/operator", operator or "")}
    key = KEY_PREFIX + _url64(status["validator_info"]["pub_key"]["value"])
    facts["validator_key"] = key if facts["validators"].get(key) else None
    low = max(height - LAST + 1, int(status["sync_info"]["earliest_block_height"]), 1)
    if height:
        blocks = [rpc.block(h) for h in range(low, height + 1)]
        facts["last_block_ms"] = blocks[-1]["time_ms"]
        if len(blocks) > 1:
            facts["block_ms"] = (blocks[-1]["time_ms"] - blocks[0]["time_ms"]) / (len(blocks) - 1)
        if facts["validator_key"] is not None:
            commits = [b["signers"] for b in blocks if b["signers"] is not None]
            facts["signed"] = [sum(address_of(key) in c for c in commits), len(commits)]
    if home is not None:
        facts["disk_free"] = shutil.disk_usage(home).free
    return facts


def _url64(text: str) -> str:
    return text.replace("+", "-").replace("/", "_").rstrip("=")


def needs(facts: dict[str, Any], unfit: Callable[..., str | None] = versions.unfit) -> list[str]:
    """What of this needs its operator, most pressing first. Each says what to do."""
    out: list[str] = []
    height, block_ms = facts["height"], facts["block_ms"] or 1000.0

    def left(until: int) -> str:
        return f"at height {until}, in {span(max(until - height, 0) * block_ms)}"

    if facts["last_block_ms"] is not None:
        age = facts["now_ms"] - facts["last_block_ms"]
        if age < -5_000:
            out.append(f"This machine's clock is {span(-age)} behind the last block: set it by a time server.")
        elif not facts["catching_up"] and age > max(60_000, 20 * block_ms):
            out.append(f"The last block is from {span(age)} ago: the chain stands still, this node is cut off from it, or this "
                       "machine's clock is ahead.")
    if facts["catching_up"]:
        out.append(f"The node is still catching up, at height {height}: what it says below is as old as that.")
    if not facts["peers"] and set(facts["validators"]) != {facts["validator_key"]}:
        out.append("The node is connected to no other: look at its peers, and whether its port can be reached.")
    if facts["signed"] is not None and facts["signed"][0] < 0.9 * facts["signed"][1]:
        signed, of = facts["signed"]
        out.append(f"Only {signed} of this validator's votes are in the last {of} blocks: it is too slow, or its votes don't arrive. "
                   "A validator whose votes are missing for long is suspended.")
    if facts["disk_free"] is not None and facts["disk_free"] < LOW_DISK:
        out.append(f"The disk has {facts['disk_free'] / 2**30:.1f} GB left: a node that can't write stops.")
    for ahead in facts["versions_ahead"]:
        if (why := unfit(ahead["version"], ahead["effective_at"], ahead["version"]["environment"])) is not None:
            out.append(f"Version {ahead['version']['number']} of the rules is accepted ({ahead['change_id']}), and takes effect from "
                       f"height {ahead['effective_at']} on, {span(max(ahead['effective_at'] - height, 0) * block_ms)} from now. {why}")
    op = facts["operator"]
    if op is None:
        return out
    if op["left_at"] is not None:
        return [*out, f"Operator {op['operator_id']} left the network at height {op['left_at']}: joinNetwork brings it back."]
    if op.get("guest"):  # an older node does not say
        out.append(f"Operator {op['operator_id']} is a guest: it shares one place in every draw with all other guests, until two members or "
                   f"validators of different owners vouch for it ({len(op['vouched_by'])} so far; vouchFor).")
    for key, v in op["validators"].items():
        if v["status"] == "suspended":
            out.append(f"Validator {key} is suspended: once it runs again, ask for its return (proposeValidatorRemoval with the "
                       "action reinstate, by any validator's operator).")
        if v["term_ends"] is not None and v["term_ends"] - height < SOON * facts["validator_term"]:
            out.append(f"The seat of validator {key} ends {left(v['term_ends'])}: whoever wants it again applies (applyValidator).")
    if (member := op["member"]) is not None and member["until"] - height < SOON * facts["member_term"]:
        out.append(f"The membership of {op['operator_id']} ends {left(member['until'])}: renewMembership keeps it.")
    for node, status in op["nodes"].items():
        if status in ("Registered", "Suspended"):
            out.append(f"Node {node} is {status.lower()}: it gets no roles until " +
                       ("activateNode." if status == "Registered" else "it is reinstated (reinstateNode)."))
    for w in op["waiting"]:
        out.append(f"Your vote is asked: {w['kind']} {w['id']}, from {w['about']}, until height {w['until']}, "
                   f"{span(max(w['until'] - height, 0) * block_ms)} from now ({w['operation']}).")
    return out


def summary(facts: dict[str, Any]) -> str:
    lines = [f"network {facts['network_id']}, height {facts['height']}, {facts['peers']} peers"
             + (f", a block every {facts['block_ms'] / 1000:.1f} s" if facts["block_ms"] else "")]
    if facts["validator_key"] is not None:
        lines.append(f"validator {facts['validator_key']}: {facts['signed'][0]} of its votes in the last {facts['signed'][1]} blocks")
    if (op := facts["operator"]) is not None:
        member = op["member"]
        said = [f"{op['coins'] / 1_000_000:,.6f} coins"] if op["coins"] else []
        said += [f"node {n} {s.lower()}" for n, s in op["nodes"].items()]
        said += [f"gateway {g} {'runs' if at is None else 'stopped'}" for g, at in op["gateways"].items()]
        said += ["member" + (f", which doesn't count now ({member['rests']})" if member["rests"] else "")] if member else []
        said += [f"office: {op['office']['name']}"] if op["office"] else []
        lines.append(f"operator {op['operator_id']}: {'; '.join(said) or 'registered'}")
    return "\n".join(lines)
