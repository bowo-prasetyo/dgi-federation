"""Branches for tests (ADR 0017 §3.2): a group's choices, its signatures, and the network or federation that it starts."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, replace
from typing import Any

from dgi import branching
from dgi import config as config_module
from dgi.canonical import hash_value
from dgi.config import _key, build_federation
from dgi.consensus import ConsensusParams, Genesis, private_key, public_bytes
from dgi.keys import KeyPair
from dgi.presence import build_join_network
from dgi.simnet import SimulatedNetwork

TEXT, ASKED, DOCUMENT = hash_value("the branch's constitution"), hash_value("asked of a member"), hash_value("why")
PARAMS = {"rule_notice": 5, "rule_voting": 10, "rule_wait": 5, "setting_notice": 5, "setting_voting": 10, "setting_wait": 5}


def key(name: str) -> KeyPair:
    return KeyPair.from_seed(hashlib.sha256(name.encode()).digest())


@dataclass
class Group:
    """Four validators and five members who start a branch, with their keys. ``known``: of the ancestor's operators."""

    tag: str = "b"
    known: dict[str, KeyPair] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.seeds = [f"{self.tag}/validator/{i}".encode() for i in range(4)]
        names = [*sorted(self.known), *(f"{self.tag}-{i}" for i in range(9))][:9]
        self.keys = {n: self.known.get(n) or key(f"operator {n}") for n in names}
        self.validators, self.members = names[:4], names[4:]

    def choices(self, **other: Any) -> dict[str, Any]:
        return {
            "name": self.tag, "document_hash": DOCUMENT, "params": PARAMS,
            "validators": [{"public_key": public_bytes(private_key(s)).hex(), "power": 10, "operator_id": o,
                            "operator_public_key": self.keys[o].public} for s, o in zip(self.seeds, self.validators)],
            "governance": {"members": [{"operator_id": o, "public_key": self.keys[o].public} for o in self.members],
                           "member_criteria": ASKED, "constitution": TEXT}, **other}

    def sign(self, genesis: Genesis, copy: branching.Copy) -> Genesis:
        for o, k in self.keys.items():
            genesis = branching.sign(genesis, copy, o, k)
        return genesis

    def genesis(self, copy: branching.Copy, **other: Any) -> Genesis:
        return self.sign(branching.plan(copy, self.choices(**other)), copy)

    def network(self, genesis: Genesis, **kw: Any) -> SimulatedNetwork:
        return SimulatedNetwork(genesis.chain_id, given=genesis, seeds=self.seeds, **kw)


def params(**kw: Any) -> ConsensusParams:
    return replace(ConsensusParams(vote_extensions=True), **kw)


def federation(monkeypatch: Any, cfg: Any, tasks: Any, genesis: Genesis, **kw: Any) -> Any:
    """The ancestor's federation, ``cfg``, on the single-validator orderer of the branch: the same nodes, with the same keys."""
    with monkeypatch.context() as m:
        m.setattr(config_module, "Genesis", lambda *a, **k: genesis)
        m.setattr(config_module, "_key", lambda c, d, name: _key(cfg, d, name))
        return build_federation(replace(cfg, network_id=genesis.chain_id), tasks, **kw)


def comes(genesis: Genesis, state: Any, op: str, okey: KeyPair) -> tuple[str, dict[str, Any]]:
    return "joinNetwork", build_join_network(genesis.chain_id, operator_id=op, operator_key=okey,
                                             number=state.operator_presence[op]["number"] + 1)
