"""Recovery on CometBFT when no validator holds the last extended commit (ADR 0007 §21,
Amendment 7: the CometBFT side of Amendment 5).

The steps, each a command of ``python -m dgi.cometbft.recovery``, run on stopped validators:

1. ``stop-point``: a validator's stop point, from its application's store: the last height it
   committed, with that block's hash and app hash (§16.2 item 1).
2. ``restart``: the restart configuration as CometBFT's ``genesis.json``: the chain's genesis
   with the new recovery added to ``app_state`` (``{"dgi": {"recoveries": [...]}}``), the same
   chain id, validators and parameters, ``initial_height`` H + 1, and ``app_hash`` the app hash
   at H. CometBFT, started on it with an empty store, begins the chain at H + 1. Until the
   application commits past H it reports no block, so CometBFT calls ``InitChain``, which it
   answers with the app hash at H; CometBFT checks that hash against the genesis.
3. ``vote``: a validator's recovery vote, signed with its consensus key
   (``priv_validator_key.json``), over an extension made with the application's own code over
   the operations clients sent again before the cutoff (§16.2 items 3 and 4). It refuses while
   the validator's CometBFT store is present: a validator that kept its store restarts from it
   (Revision 1, step 0). The operations the vote reports are kept with it, and the validator
   proposes them at H + 1, as mempools were lost.
4. ``certificate``: the votes assembled and checked (§16.2 item 5), as the recovery package,
   ``{"config_hash", "certificate"}``. The votes that count are those of the validators at the
   stop point: give it ``--stop-point`` if they are no longer the genesis's (ADR 0015 §3.2).

Each validator then installs the package as ``recovery.json`` in its application's directory,
replaces its ``genesis.json`` with the restart configuration, clears CometBFT's store and its
signer's state (``cometbft unsafe-reset-all``) and starts. One that joined by state sync turns
``statesync`` off in ``config.toml`` first: with its store cleared, CometBFT would sync again. The application refuses a package for
another configuration, and puts the certificate first in its proposal for H + 1.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ..consensus import (
    Genesis,
    Recovery,
    ReportsError,
    Validator,
    ValidatorSet,
    certificate,
    genesis_hash,
    hash_bytes,
    make_recovery_vote,
    public_bytes,
    verify_certificate,
)
from ..orderer import (
    MAX_MEMPOOL_BYTES,
    MAX_MEMPOOL_TXS,
    Application,
    BlockStore,
    Mempool,
    submit_to,
)
from .app import load_genesis

PACKAGE = "recovery.json"  # the package a validator restarts under, in its application's directory
SIGNED = "recovery-votes.json"  # the recovery votes it has signed, by number, beside its store


class RecoveryRefused(Exception):
    """A validator will not sign this recovery vote (§16.2 items 1 and 4, §16.7)."""


def _application(app_home: Path, genesis: Genesis) -> Application:
    store = BlockStore(app_home / "application.sqlite", genesis.chain_id, "application", genesis.start)
    app = Application(genesis.chain_id, store, None, genesis=genesis)
    app.load()  # every stored block, its results and app hash checked
    if app.needs is not None:  # it can't judge the block after the stop point (ADR 0016 §3.3 item 20)
        raise RecoveryRefused(app.needs)
    return app


def stop_point(app_home: Path, genesis: Genesis) -> dict[str, Any]:
    """The last block the validator's application committed: height, block hash and app hash; and the validators at that
    height, whose votes a recovery needs (ADR 0007 §34.3 item 7)."""
    app = _application(app_home, genesis)
    height, app_hash = app.info()
    return {"height": height, "block_hash": app.last_block_hash, "app_hash": app_hash,
            "validators": [{"public_key": v.public_key.hex(), "power": v.power} for v in app.validator_set(height).validators]}


def set_at(point: dict[str, Any]) -> ValidatorSet:
    """The validators at a stop point, as :func:`stop_point` gives it."""
    return ValidatorSet(tuple(Validator(bytes.fromhex(v["public_key"]), v["power"]) for v in point["validators"]))


def restart_genesis(cmt_genesis: dict[str, Any], point: dict[str, Any]) -> dict[str, Any]:
    """CometBFT's ``genesis.json`` for the restart at the stop point ``point``: the chain's
    genesis with the next recovery added (§16.2 item 2)."""
    doc = json.loads(json.dumps(cmt_genesis))
    dgi = doc.setdefault("app_state", {}).setdefault("dgi", {})
    recoveries = dgi.setdefault("recoveries", [])
    recoveries.append(asdict(Recovery(len(recoveries) + 1, point["height"], point["block_hash"], point["app_hash"])))
    doc["initial_height"] = str(point["height"] + 1)
    doc["app_hash"] = hash_bytes(point["app_hash"]).hex().upper()
    return doc


def consensus_key(cmt_home: Path) -> Ed25519PrivateKey:
    """The validator's consensus key, from CometBFT's ``priv_validator_key.json``."""
    doc = json.loads((cmt_home / "config" / "priv_validator_key.json").read_text())
    if doc["priv_key"]["type"] != "tendermint/PrivKeyEd25519":
        raise RecoveryRefused(f"consensus key type {doc['priv_key']['type']}: only Ed25519 keys sign recovery votes")
    return Ed25519PrivateKey.from_private_bytes(base64.b64decode(doc["priv_key"]["value"])[:32])


def recovery_vote(cmt_home: Path, app_home: Path, restart: Genesis, operations: list[str]) -> dict[str, str]:
    """The validator's recovery vote for the restart configuration ``restart`` (§16.2 items 3 and
    4): at most one per recovery number, kept beside its store; only for its own stop point;
    never while its CometBFT store is present (§16.7)."""
    rec = restart.recovery
    if rec is None:
        raise RecoveryRefused("a recovery vote is for a restart configuration")
    signed_path = app_home / SIGNED
    signed = json.loads(signed_path.read_text()) if signed_path.exists() else {}
    config = genesis_hash(restart)
    previous = signed.get(str(rec.number))
    if previous is not None:
        if previous["config_hash"] != config:
            raise RecoveryRefused(f"recovery {rec.number} was already signed for another configuration")
        return previous["vote"]
    if (cmt_home / "data" / "blockstore.db").exists():
        raise RecoveryRefused("this validator's CometBFT store is present: if it holds the extended commit of height "
                              f"{rec.height}, the chain continues from it without a recovery (ADR 0007 §16.7); "
                              "a validator signs only once its store is lost")
    key = consensus_key(cmt_home)
    app = _application(app_home, replace(restart, recoveries=restart.recoveries[:-1]))
    height, app_hash = app.info()
    if (height, app.last_block_hash, app_hash) != (rec.height, rec.block_hash, rec.app_hash):
        raise RecoveryRefused(f"this validator committed block {app.last_block_hash} at height {height}, app hash "
                              f"{app_hash}: not the restart's stop point")
    if app.validator_set(height).validator(Validator(public_bytes(key), 1).address) is None:
        raise RecoveryRefused(f"this key was not a validator's at the stop point, height {height}")
    pool = Mempool(MAX_MEMPOOL_TXS, MAX_MEMPOOL_BYTES)
    for tx in operations:  # the operations clients sent again before the cutoff
        submit_to(app, pool, tx)
    vote = make_recovery_vote(key, restart, app.extend_vote(app.last_block_hash, pool.txs()))
    # The operations the vote reports are kept with it: after the restart this validator holds
    # them, as a validator that reported an operation holds it (§11.6 item 3, §21.2 item 5).
    signed[str(rec.number)] = {"config_hash": config, "vote": vote, "operations": pool.txs()}
    signed_path.write_text(json.dumps(signed, sort_keys=True))
    return vote


def kept_operations(app_home: Path, restart: Genesis) -> list[str]:
    """The operations this validator's recovery vote for ``restart`` reported, as admitted at
    the cutoff; none if it signed no vote for that configuration."""
    rec = restart.recovery
    path = app_home / SIGNED
    if rec is None or not path.exists():
        return []
    entry = json.loads(path.read_text()).get(str(rec.number))
    if entry is None or entry["config_hash"] != genesis_hash(restart):
        return []
    return list(entry.get("operations", []))


def package(restart: Genesis, votes: list[dict[str, str]], validators: ValidatorSet | None = None) -> dict[str, Any]:
    """The recovery package: the certificate, checked, with the configuration's hash. ``validators``: those at the stop
    point; by default the genesis's."""
    cert = certificate(restart, votes)
    verify_certificate(restart, cert, validators=validators)
    return {"config_hash": genesis_hash(restart), "certificate": cert}


def load_package(app_home: Path, restart: Genesis, validators: ValidatorSet | None = None) -> dict[str, Any] | None:
    """The certificate of the package installed for ``restart``, or None if none is installed. ``validators`` as above.
    A package for another configuration is refused: the operator installed the wrong one."""
    path = app_home / PACKAGE
    if not path.exists():
        return None
    doc = json.loads(path.read_text())
    if doc.get("config_hash") != genesis_hash(restart):
        raise ReportsError("the recovery package is for another restart configuration")
    verify_certificate(restart, doc["certificate"], validators=validators)
    return doc["certificate"]


# -- the commands ------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m dgi.cometbft.recovery", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("stop-point", help="a validator's stop point, from its application's store")
    p.add_argument("--app-home", type=Path, required=True)
    p.add_argument("--genesis", type=Path, required=True, help="the chain's current genesis.json")
    p = sub.add_parser("restart", help="the restart configuration, as CometBFT's genesis.json")
    p.add_argument("--genesis", type=Path, required=True)
    p.add_argument("--stop-point", type=Path, required=True, help="the stop point, as stop-point prints it")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("vote", help="this validator's recovery vote")
    p.add_argument("--home", type=Path, required=True, help="the validator's CometBFT home")
    p.add_argument("--app-home", type=Path, required=True)
    p.add_argument("--restart", type=Path, required=True, help="the restart configuration's genesis.json")
    p.add_argument("--operations", type=Path, help="operations clients sent again before the cutoff, one a line")
    p = sub.add_parser("certificate", help="the recovery package, from the votes")
    p.add_argument("--restart", type=Path, required=True)
    p.add_argument("--stop-point", type=Path, help="the stop point, as stop-point prints it: needed if the validators "
                   "were no longer the genesis's")
    p.add_argument("votes", type=Path, nargs="+")
    args = parser.parse_args(argv)
    try:
        if args.command == "stop-point":
            out: Any = stop_point(args.app_home, load_genesis(args.genesis))
        elif args.command == "restart":
            doc = restart_genesis(json.loads(args.genesis.read_text()), json.loads(args.stop_point.read_text()))
            args.out.write_text(json.dumps(doc, indent=2))
            out = {"config_hash": genesis_hash(load_genesis(args.out))}
        elif args.command == "vote":
            ops = [line for line in args.operations.read_text().splitlines() if line.strip()] if args.operations else []
            out = recovery_vote(args.home, args.app_home, load_genesis(args.restart), ops)
        else:
            out = package(load_genesis(args.restart), [json.loads(p.read_text()) for p in args.votes],
                          set_at(json.loads(args.stop_point.read_text())) if args.stop_point else None)
    except (RecoveryRefused, ReportsError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


__all__ = ["PACKAGE", "SIGNED", "RecoveryRefused", "consensus_key", "kept_operations", "load_package", "package",
           "recovery_vote", "restart_genesis", "set_at", "stop_point"]

if __name__ == "__main__":
    raise SystemExit(main())
