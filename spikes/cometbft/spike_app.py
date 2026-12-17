"""A throwaway ABCI 2.0 application for the CometBFT spike of ADR 0007 §5.4.

It speaks ABCI's socket protocol directly, from CometBFT's own protobuf
definitions (generated into ``gen/`` by ``gen_protos.sh``), with no Python
ABCI library. It is not the state machine of ADR 0007: it only records what
CometBFT gives the application, and checks the claims §10.6.6 and §10.6.7
rest on.

What it does at each call:

* ``ExtendVote`` returns an extension naming the height, the round and the
  validator, padded to ``SPIKE_EXT_BYTES`` bytes.
* ``PrepareProposal`` logs every field of ``local_last_commit``, verifies each
  extension signature itself, over sign bytes built *without* a block id, and
  puts the extended votes in the block as its first transaction, the way
  ``inclusionReports`` would.
* ``ProcessProposal`` verifies that transaction from the block alone, against
  the validator keys from ``InitChain``, the round CometBFT gives in
  ``proposed_last_commit``, and more than two thirds of the voting power.
* ``FinalizeBlock`` and ``Commit`` keep a small app hash and persist it, so
  that a node can be stopped and restarted.

Everything it observes goes to ``<home>/spike.log`` as one JSON object a line.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import struct
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "gen"))

from cryptography.exceptions import InvalidSignature  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey  # noqa: E402

from tendermint.abci import types_pb2 as abci  # noqa: E402
from tendermint.types import canonical_pb2  # noqa: E402

HOME = Path(os.environ["SPIKE_HOME"])
NAME = os.environ.get("SPIKE_NAME", HOME.name)
EXT_BYTES = int(os.environ.get("SPIKE_EXT_BYTES", "64"))
REPORT_TAG = b"REPORTS:"

LOCK = threading.RLock()
STATE_FILE = HOME / "spike_state.json"
LOG_FILE = HOME / "spike.log"


def log(event: str, **fields) -> None:
    with LOCK, LOG_FILE.open("a") as f:
        f.write(json.dumps({"node": NAME, "event": event, **fields}) + "\n")


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"height": 0, "app_hash": "", "chain_id": "", "validators": {}, "block_hash": {}}


STATE = load_state()
PENDING: dict = {}


def save_state() -> None:
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(STATE))
    os.replace(tmp, STATE_FILE)


# --- framing: an unsigned varint length, then the message (protoio delimited) ---

def read_uvarint(conn: socket.socket) -> int | None:
    shift = result = 0
    while True:
        b = conn.recv(1)
        if not b:
            return None
        result |= (b[0] & 0x7F) << shift
        if not b[0] & 0x80:
            return result
        shift += 7


def uvarint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    return bytes(buf)


# --- the checks ---

def extension_sign_bytes(ext: bytes, height: int, rnd: int, chain_id: str) -> bytes:
    """CometBFT's VoteExtensionSignBytes: a delimited CanonicalVoteExtension.

    It has no block id field; if signatures verify over these bytes, the
    extension signature does not cover the block id."""
    msg = canonical_pb2.CanonicalVoteExtension(extension=ext, height=height, round=rnd, chain_id=chain_id)
    body = msg.SerializeToString()
    return uvarint(len(body)) + body


def verify_votes(commit: abci.ExtendedCommitInfo, height: int) -> dict:
    """Verify each extended vote of the commit for `height` the way §10.6.6 would."""
    vals = STATE["validators"]
    total = sum(v["power"] for v in vals.values())
    good_power, results = 0, []
    for v in commit.votes:
        addr = v.validator.address.hex()
        entry = {"addr": addr[:12], "power": v.validator.power, "flag": v.block_id_flag,
                 "ext_len": len(v.vote_extension), "sig_len": len(v.extension_signature)}
        key = vals.get(addr)
        if v.block_id_flag != 2 or key is None:  # 2 = BLOCK_ID_FLAG_COMMIT
            entry["ok"] = False
        else:
            pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key["pub"]))
            try:
                pub.verify(v.extension_signature,
                           extension_sign_bytes(v.vote_extension, height, commit.round, STATE["chain_id"]))
                entry["ok"] = True
                entry["names_block"] = v.vote_extension[:32].hex() == STATE["block_hash"].get(str(height), "")
                good_power += v.validator.power
            except InvalidSignature:
                entry["ok"] = False
        results.append(entry)
    return {"total_power": total, "verified_power": good_power,
            "over_two_thirds": 3 * good_power > 2 * total, "votes": results}


# --- handlers ---

def h_info(req):
    return abci.Response(info=abci.ResponseInfo(
        data="dgi-spike", version="0", app_version=1,
        last_block_height=STATE["height"], last_block_app_hash=bytes.fromhex(STATE["app_hash"])))


def h_init_chain(req):
    r = req.init_chain
    STATE["chain_id"] = r.chain_id
    for vu in r.validators:
        pub = vu.pub_key.ed25519
        addr = hashlib.sha256(pub).digest()[:20].hex()
        STATE["validators"][addr] = {"pub": pub.hex(), "power": vu.power}
    save_state()
    log("init_chain", chain_id=r.chain_id, validators=len(r.validators),
        vote_extensions_enable_height=r.consensus_params.abci.vote_extensions_enable_height,
        block_max_bytes=r.consensus_params.block.max_bytes)
    return abci.Response(init_chain=abci.ResponseInitChain())


def h_extend_vote(req):
    r = req.extend_vote
    # RequestExtendVote has no round. It has the hash of the block being
    # precommitted, which the extension carries in its first 32 bytes, so the
    # extension signature covers the block hash after all (see the README).
    head = r.hash + f"|h={r.height}|v={NAME}|".encode()
    ext = head + b"\x00" * max(0, EXT_BYTES - len(head))
    log("extend_vote", height=r.height, block_hash=r.hash.hex()[:16], ext_len=len(ext),
        request_fields=sorted(f.name for f in abci.RequestExtendVote.DESCRIPTOR.fields))
    return abci.Response(extend_vote=abci.ResponseExtendVote(vote_extension=ext))


def h_verify_vote_extension(req):
    r = req.verify_vote_extension
    ok = r.vote_extension[:32] == r.hash
    if not ok:
        log("verify_vote_extension", height=r.height, accept=False)
    return abci.Response(verify_vote_extension=abci.ResponseVerifyVoteExtension(status=1 if ok else 2))


def h_prepare_proposal(req):
    r = req.prepare_proposal
    c = r.local_last_commit
    fields = sorted(f.name for f in abci.ExtendedVoteInfo.DESCRIPTOR.fields)
    check = verify_votes(c, r.height - 1) if r.height > 1 else None
    log("prepare_proposal", height=r.height, last_commit_round=c.round, votes=len(c.votes),
        extended_vote_fields=fields, check=check)
    txs = list(r.txs)
    if r.height > 1 and len(c.votes):
        txs = [REPORT_TAG + c.SerializeToString()] + txs
    return abci.Response(prepare_proposal=abci.ResponsePrepareProposal(txs=txs))


def h_process_proposal(req):
    r = req.process_proposal
    accept, why = True, "no reports expected"
    if r.height > 1 and STATE["height"] >= 1:
        if not r.txs or not r.txs[0].startswith(REPORT_TAG):
            accept, why = False, "no reports"
        else:
            c = abci.ExtendedCommitInfo()
            c.ParseFromString(r.txs[0][len(REPORT_TAG):])
            check = verify_votes(c, r.height - 1)
            if c.round != r.proposed_last_commit.round:
                accept, why = False, "round differs from proposed_last_commit"
            elif not check["over_two_thirds"]:
                accept, why = False, "two thirds not verified"
            elif not all(v.get("names_block") for v in check["votes"] if v["ok"]):
                accept, why = False, "an extension names another block"
            else:
                why = "verified"
    log("process_proposal", height=r.height, proposed_last_commit_round=r.proposed_last_commit.round,
        commit_info_fields=sorted(f.name for f in abci.VoteInfo.DESCRIPTOR.fields), accept=accept, why=why)
    return abci.Response(process_proposal=abci.ResponseProcessProposal(status=1 if accept else 2))


def h_finalize_block(req):
    r = req.finalize_block
    h = hashlib.sha256(bytes.fromhex(STATE["app_hash"]))
    for tx in r.txs:
        h.update(hashlib.sha256(tx).digest())
    PENDING.update(height=r.height, app_hash=h.hexdigest(), block_hash=r.hash.hex())
    log("finalize_block", height=r.height, block_hash=r.hash.hex()[:16],
        decided_last_commit_round=r.decided_last_commit.round, txs=len(r.txs))
    return abci.Response(finalize_block=abci.ResponseFinalizeBlock(
        tx_results=[abci.ExecTxResult(code=0) for _ in r.txs], app_hash=bytes.fromhex(PENDING["app_hash"])))


def h_commit(req):
    STATE["height"], STATE["app_hash"] = PENDING["height"], PENDING["app_hash"]
    STATE["block_hash"][str(PENDING["height"])] = PENDING["block_hash"]
    save_state()
    log("commit", height=STATE["height"])
    return abci.Response(commit=abci.ResponseCommit())


HANDLERS = {
    "echo": lambda q: abci.Response(echo=abci.ResponseEcho(message=q.echo.message)),
    "flush": lambda q: abci.Response(flush=abci.ResponseFlush()),
    "info": h_info,
    "init_chain": h_init_chain,
    "query": lambda q: abci.Response(query=abci.ResponseQuery()),
    "check_tx": lambda q: abci.Response(check_tx=abci.ResponseCheckTx(code=0)),
    "commit": h_commit,
    "list_snapshots": lambda q: abci.Response(list_snapshots=abci.ResponseListSnapshots()),
    "offer_snapshot": lambda q: abci.Response(offer_snapshot=abci.ResponseOfferSnapshot()),
    "load_snapshot_chunk": lambda q: abci.Response(load_snapshot_chunk=abci.ResponseLoadSnapshotChunk()),
    "apply_snapshot_chunk": lambda q: abci.Response(apply_snapshot_chunk=abci.ResponseApplySnapshotChunk()),
    "prepare_proposal": h_prepare_proposal,
    "process_proposal": h_process_proposal,
    "extend_vote": h_extend_vote,
    "verify_vote_extension": h_verify_vote_extension,
    "finalize_block": h_finalize_block,
}


def serve(conn: socket.socket) -> None:
    try:
        while True:
            n = read_uvarint(conn)
            if n is None:
                return
            req = abci.Request()
            req.ParseFromString(recv_exact(conn, n))
            kind = req.WhichOneof("value")
            with LOCK if kind not in ("echo", "flush") else _nolock():
                resp = HANDLERS[kind](req)
            body = resp.SerializeToString()
            conn.sendall(uvarint(len(body)) + body)
    except ConnectionError:
        return
    finally:
        conn.close()


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def main() -> None:
    port = int(os.environ["SPIKE_ABCI_PORT"])
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen()
    log("listening", port=port, height=STATE["height"])
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=serve, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()
