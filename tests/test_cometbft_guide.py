"""The guide for joining, word for word (ADR 0020 §3.1 item 6, checks 1 and 5 of §6).

Four validators, five members and a gateway run a network with AI nodes of their own. A newcomer with an empty directory goes
through ``docs/join`` from its first page to its last: each command there is run as it is written, by a shell, at a terminal
where the newcomer types passwords and ``yes``. Another one reads the page about gateways, as its rule needs. The test plays only the others: whoever votes on the newcomer, whoever the
newcomer votes on, and the makers of its model.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import json
import os
import pty
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

import test_cometbft_messages
from test_cometbft import cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_gateway_network import HOST, Deployment
from test_cometbft_messages import Nodes
from test_gateway_network import hold_ports

from dgi.admission import application_id, build_application, build_vote
from dgi.canonical import hash_value
from dgi.cli import main
from dgi.consensus import Governance
from dgi.do import PERSON, file_hash
from dgi.gateway.mail import connect_messages
from dgi.gateways import LIMITED_ACTIONS
from dgi.guests import build_vouch
from dgi.keys import KeyPair
from dgi.membership import (
    build_member_application,
    build_member_vote,
    member_application_id,
)
from dgi.validators import build_affiliation, build_approval

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "join"
PAGES = sorted(GUIDE.glob("[0-9]-*.md"))
WORD = "a password of the newcomer"
STAYS = re.compile(r"(^|\s)dgi (start|node serve|gateway serve|checker serve)\s")
NOTICE = 10
ASKED, TEXT, WANTED = hash_value("what is asked of a member"), hash_value("the constitution"), hash_value("what is asked of a validator")
MEMBERS = {f"m-{i}": KeyPair.from_seed(bytes([i + 1]) * 32) for i in range(5)}


def blocks(page: Path) -> list[str]:
    return re.findall(r"^```bash\n(.*?)^```$", page.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)


class Newcomer:
    """A directory with nothing in it, and a terminal."""

    def __init__(self, directory: Path, env: dict[str, str]) -> None:
        directory.mkdir()
        self.dir, self.running = directory, []
        self.env = {"PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin", "HOME": str(directory), "TERM": "dumb",
                    "DGI_COMETBFT_BIN": os.environ["DGI_COMETBFT_BIN"], **env}
        self.said: list[str] = []

    def run(self, block: str, timeout: float = 90) -> tuple[int, str]:
        """Runs a block as it is written, and answers what it asks."""
        ours, theirs = pty.openpty()
        proc = subprocess.Popen(["bash", "-ec", block], cwd=self.dir, env=self.env, stdin=theirs, stdout=theirs, stderr=theirs, start_new_session=True)
        os.close(theirs)
        out, seen, end = "", 0, time.monotonic() + timeout
        while True:
            if time.monotonic() > end:
                proc.kill()
                raise AssertionError(f"no end after {timeout} s:\n{block}\n{out}")
            if not select.select([ours], [], [], 0.2)[0]:
                continue
            try:
                out += os.read(ours, 65536).decode()
            except OSError:  # it has ended
                break
            if re.search(r"(assword[^\n]*|Again): $", out[seen:]):
                os.write(ours, WORD.encode() + b"\n")
                seen = len(out)
            elif out[seen:].endswith("Type yes: "):
                os.write(ours, b"yes\n")
                seen = len(out)
        code = proc.wait(timeout=20)
        os.close(ours)  # only now: hanging up kills a shell that is still about to end
        self.said.append(f"$ {block}{out}")
        return code, out

    def leave_running(self, block: str) -> Path:
        log = self.dir / f"window-{len(self.running)}.out"
        with log.open("ab") as out:
            self.running.append(subprocess.Popen(["bash", "-ec", f"exec env {block.strip()}"], cwd=self.dir, env=self.env, stdin=subprocess.DEVNULL,
                                                 stdout=out, stderr=subprocess.STDOUT, start_new_session=True))
        return log

    def close(self) -> list[int]:
        for p in reversed(self.running):
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
        codes = []
        for p in self.running:
            try:
                codes.append(p.wait(timeout=45))
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                codes.append(p.wait())
        return codes


class Model(BaseHTTPRequestHandler):
    """A model behind the address that Ollama has. It always says the same, and the first time something that is no answer."""

    asked = 0

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        Model.asked += 1
        text = "It is 4." if Model.asked == 1 else '{"answer": "4", "rationale": "counted", "verdict": "accept", "concerns": [], "own_answer": "4"}'
        said = json.dumps({"id": "1", "object": "chat.completion", "model": "qwen2.5:7b-instruct", "choices": [{
            "index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    def log_message(self, *_args) -> None:
        pass


class Network:
    """The others."""

    def __init__(self, d: Deployment) -> None:
        self.d, self.net, self.id = d, d.net, d.cfg.network_id
        self.rpc = f"http://{HOST}:{d.net.nodes[0].rpc}"

    def until(self, what: str, predicate, timeout: float = 90):
        return self.net.wait(predicate, timeout, what)

    def operator(self, op: str) -> dict:
        return self.net.ask("/operator", op)["operator"]

    def after_notice(self) -> None:
        self.net.wait_height(self.net.committed(0) + NOTICE + 2, 0)

    def vouch(self, subject: str, key: str, *by: str) -> None:
        for op in by:
            said = self.operator(op)
            self.d.commit("vouchFor", build_vouch(self.id, operator_id=op, operator_key=MEMBERS[op], subject=subject, subject_key=key,
                                                  number=len(said["vouches_for"]) + 1))

    def admit_member(self, aid: str) -> None:
        for op in ("m-0", "m-1", "m-2"):
            self.d.commit("voteAsMember", build_member_vote(self.id, operator_id=op, operator_key=MEMBERS[op], ballot_id=aid, number=1))

    def admit_validator(self, aid: str) -> None:
        for i in range(3):
            self.d.commit("voteOnApplication", build_vote(self.id, application_id=aid, number=1, validator_key=self.net.consensus_key(i)))

    def another_member(self) -> str:
        key = KeyPair.from_seed(b"e" * 32)
        p = build_member_application(
            self.id, operator_id="eve", operator_key=key, number=1, criteria_hash=ASKED, disclosure_hash=hash_value("d"), valid_until=self.net.committed(0) + 3000,
            affiliation=build_affiliation(self.id, operator_id="eve", operator_key=key, group=None, version=1))
        self.d.commit("applyMember", p)
        return member_application_id(p["body"])

    def another_validator(self) -> str:
        key = KeyPair.from_seed(b"f" * 32)
        p = build_application(
            self.id, operator_id="fay", operator_key=key, validator_key=KeyPair.from_seed(b"g" * 32), power=1, number=1, criteria_hash=WANTED,
            disclosure_hash=hash_value("d"), valid_until=self.net.committed(0) + 3000,
            affiliation=build_affiliation(self.id, operator_id="fay", operator_key=key, group=None, version=1))
        self.d.commit("applyValidator", p)
        return application_id(p["body"])


def test_every_page_is_run_and_names_only_what_there_is():
    """Nothing in the guide that a reader could type goes by unchecked."""
    assert len(PAGES) == 7 and all(blocks(p) for p in PAGES)
    for page in GUIDE.glob("*.md"):
        text = page.read_text(encoding="utf-8")
        assert set(re.findall(r"^```(\w*)$", text, re.MULTILINE)) <= {"bash", "sh", ""}, page
        assert ("```sh" in text) == (page.name == "README.md"), page  # the installation alone is not run here; starting-a-network.md is run by test_cometbft_founding.py
        for operation in re.findall(r"`dgi do (?!OPERATION)([a-z]\w+)", text):
            assert operation in PERSON, operation


# A short name: it is part of the path of the node's socket, which may have 107 bytes.
def test_a_newcomer_joins(cfg, tasks, tmp_path, monkeypatch, capsys):  # noqa: F811
    for port in (26656, 26657):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((HOST, port))  # the guide's own ports: fails here, with the reason, if another program has one
    d = Deployment(cfg, tasks, tmp_path, monkeypatch, 1, extra=2, validator_criteria=WANTED, params={
        "application_notice": NOTICE, "validator_trial": 5, "member_term": 4000, "application_life": 5000, "guests": True},
                   governance=Governance(tuple((op, k.public) for op, k in MEMBERS.items()), ASKED, TEXT))
    nodes = new = first = carrier = None
    (held,) = hold_ports(1)
    model = ThreadingHTTPServer((HOST, 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    try:
        question = (GUIDE / "tasks.example.jsonl").read_text()  # the others' models know its answer, too
        known = tmp_path / "known-tasks.jsonl"
        known.write_text(test_cometbft_messages.TASKS.read_text().rstrip("\n") + "\n" + json.dumps({**json.loads(question), "mock": {"correct": "4", "distractors": ["4"]}}) + "\n")
        monkeypatch.setattr(test_cometbft_messages, "TASKS", known)
        nodes = Nodes(d, 5)
        connect_messages(d.fed, d.network)
        others, net = Network(d), d.net
        for i, (op, key) in enumerate(sorted(d.fed.operator_keys.items())):  # those of the first AI nodes are known, and the newcomer isn't
            others.vouch(op, key.public, f"m-{i % 4}", f"m-{(i + 1) % 4}")
        boss = tmp_path / "validator-operator.key"
        net.operator_key(0).save(boss)
        genesis = tmp_path / "published-genesis.json"
        shutil.copy(d.genesis_file, genesis)
        listen = f"{HOST}:{held.getsockname()[1]}"
        new = Newcomer(tmp_path / "new", {
            "GENESIS": str(genesis), "GENESIS_HASH": file_hash(str(genesis)), "OPERATOR": "newcomer", "LISTEN": listen,
            "PEER": f"{net._node_id(net.nodes[0])}@{HOST}:{net.nodes[0].p2p}"})
        # What the guide tells the reader to write.
        for name in ("reason.txt", "disclosure.md"):
            (new.dir / name).write_text("words of the newcomer\n")
        (new.dir / "tasks.jsonl").write_text(question)
        (new.dir / "ai-node.password").write_text(WORD + "\n")
        (new.dir / "ai-node.password").chmod(0o600)
        example = (GUIDE / "ai-node.example.toml").read_text()
        (new.dir / "ai-node.toml").write_text(example.replace("YOUR-OPERATOR", "newcomer").replace("THE-NETWORKS-ID", d.cfg.network_id)
                                              .replace("localhost:11434", f"{HOST}:{model.server_address[1]}"))
        done: list[str] = []

        def command(*args: str) -> str:
            capsys.readouterr()
            code = main(list(args))
            said = capsys.readouterr()
            assert code == 0, said
            return said.out

        def before(block: str) -> None:
            if "--in policy.json" in block:  # a validator's operator has written it, as the page says
                public = {n: main(["key", "show", str(new.dir / f"{n}.key")]) or capsys.readouterr().out.strip() for n in ("operator", "log", "tls")}
                (tmp_path / "gateways.json").write_text(json.dumps([*d.listed, {
                    "gateway_id": "carrier-gateway", "operator_id": "carrier", "operator_public_key": public["operator"],
                    "public_key": public["log"], "tls_public_key": public["tls"], "address": listen}]))
                (tmp_path / "limits.json").write_text(json.dumps(dict.fromkeys(LIMITED_ACTIONS, 12)))
                command("do", "proposeGatewayPolicy", "--gateways", str(tmp_path / "gateways.json"), "--limits", str(tmp_path / "limits.json"),
                        "--anchor-interval", "5", "--key", str(boss), "--node", others.rpc, "--yes", "--out", str(new.dir / "policy.json"))
            if "GUEST" in block:
                new.env |= {"GUEST": "gus", "GUEST_KEY": KeyPair.from_seed(b"h" * 32).public}
            if "BALLOT" in block:
                new.env["BALLOT"] = aid = others.another_member() if "voteAsMember" in block else others.another_validator()
                others.after_notice()
                code, said = new.run('dgi status --home node --operator "$OPERATOR"')
                assert code == 1 and aid in said, said  # it says which votes wait

        def after(block: str, said: str) -> None:
            if "dgi setup" in block:
                assert file_hash(str(genesis)) in said and "validator's key" in said
                # It answers questions on this machine alone, and has no switch that makes it misbehave.
                text = (new.dir / "node" / "config" / "config.toml").read_text()
                assert 'laddr = "tcp://127.0.0.1:26657"' in text and (new.dir / "node").stat().st_mode & 0o077 == 0
            if "activateNode" in block:
                assert others.operator("newcomer")["nodes"] == {"newcomer-node": "Active"}
            if "signed-policy.json" in block:
                sent = command("do", "--in", str(new.dir / "signed-policy.json"), "--node", others.rpc, "--yes")
                pid = re.search(r"vp-[0-9a-f]{32}", sent)[0]
                for i in range(3):
                    d.commit("approveValidatorChange", build_approval(others.id, proposal_id=pid, validator_key=net.consensus_key(i)))
                held.close()  # the address is the newcomer's gateway's
                assert others.operator("carrier")["gateways"] == {"carrier-gateway": None}
            if block.strip() == "dgi key show operator.key":
                code, out = new.run('dgi status --home node --operator "$OPERATOR"')
                assert code == 1 and "newcomer is a guest" in out, out
                others.vouch("newcomer", re.search(r"ed25519:\S+", said)[0], "m-3", "m-4")
                code, out = new.run('dgi status --home node --operator "$OPERATOR"')
                assert code == 0 and "guest" not in out, out
            if "vouchFor" in block:
                assert others.operator("newcomer")["vouches_for"] == ["gus"]
            if "suspendNode" in block and "signed.json" in block:  # nothing is sent by the machine with the key
                assert others.operator("newcomer")["nodes"] == {"newcomer-node": "Active"}
            if "dgi do --in signed.json" in block:
                assert others.operator("newcomer")["nodes"] == {"newcomer-node": "Suspended"}
                code, out = new.run('dgi status --home node --operator "$OPERATOR"')
                assert code == 1 and "newcomer-node is suspended" in out, out
            if "reinstateNode" in block:
                assert others.operator("newcomer")["nodes"] == {"newcomer-node": "Active"}
            if "applyMember" in block:
                others.after_notice()
                others.admit_member(re.search(r"ma-[0-9a-f]{32}", said)[0])
                assert others.operator("newcomer")["member"]["rests"] is None
            if "applyValidator" in block:
                others.after_notice()
                others.admit_validator(re.search(r"va-[0-9a-f]{32}", said)[0])
                others.until("the newcomer's signature", lambda: _signs(net, new))
                others.until("its votes", lambda: re.search(r"validator ed25519:\S+: [1-9]\d* of its votes", new.run("dgi status --home node")[1]))
                others.until("the end of its trial", lambda: not any(v["trial"] for v in others.operator("newcomer")["validators"].values()))
            if "exitValidator" in block:
                others.until("blocks without it", lambda: not _signs(net, new))
                code, out = new.run('dgi status --home node --operator "$OPERATOR"')
                assert "\nvalidator " not in out.replace("\r", ""), out
            if "dgi ask" in block:
                (line,) = map(json.loads, (new.dir / "results.jsonl").read_text().splitlines())
                assert line["status"] == "agreed" and line["record"]["accepted_answer"] == "4", line
                assert new.run(block)[0] == 0 and len((new.dir / "results.jsonl").read_text().splitlines()) == 1  # a task with a line isn't asked again
            if "leaveMembership" in block:
                assert others.operator("newcomer")["member"] is None
            if "leaveNetwork" in block:
                assert others.operator("newcomer")["left_at"] is not None

        for page in PAGES:
            if "gateway" in page.name:  # whoever runs one runs no AI node
                first, new = new, Newcomer(tmp_path / "carrier", {**new.env, "OPERATOR": "carrier", "HOME": str(tmp_path / "carrier")})
                (new.dir / "gateway.password").write_text(WORD + "\n")
                (new.dir / "gateway.password").chmod(0o600)
                assert new.run(next(b for b in blocks(PAGES[0]) if "dgi key new" in b))[0] == 0
            elif first is not None:
                carrier, new, first = new, first, None
            for block in blocks(page):
                before(block)
                if STAYS.search(block):
                    log = new.leave_running(block)
                    if "dgi start" in block:
                        others.until("the newcomer's node", lambda me=new: me.run("dgi status --home node")[0] == 0)
                    if "node serve" in block:
                        others.until("the AI node", lambda log=log: "follows" in log.read_text())
                        _until_it_has_done_a_role(d, tasks, lambda log=log: log.read_text())
                        assert "gave no answer" in log.read_text() and "no JSON object" in log.read_text()
                    if "gateway serve" in block:
                        others.until("the gateway", lambda log=log: "listens on" in log.read_text())
                    assert new.running[-1].poll() is None, log.read_text()
                else:
                    code, said = new.run(block)
                    # Status says by its code whether anything needs the reader; that is checked where it must.
                    assert code == 0 or "dgi status" in block and code == 1, said
                    after(block, said)
                done.append(block)
        assert done == [b for p in PAGES for b in blocks(p)]
        assert all(p.poll() is None for p in new.running[:1]), (new.dir / "window-0.out").read_text()[-3000:]

        # Check 5 of §6, on a real chain: cut off from the others it says so, and once stopped too.
        new.env["DGI_KEY_PASSWORD"] = WORD
        net.stop(*range(4))
        time.sleep(1)
        code, said = new.run("dgi status --home node --json")
        assert code == 1 and any("connected to no other" in n for n in json.loads(said)["needs"]), said
        assert carrier.close() == [0]
        codes = new.close()
        assert codes[0] == 0, (new.dir / "window-0.out").read_text()[-3000:]
        code, said = new.run("dgi status --home node")
        assert code == 1 and "No node answers" in said
        # The password was typed at a terminal often, and is nowhere.
        assert WORD not in "".join(new.said) and WORD not in "".join(p.read_text(errors="replace") for p in new.dir.glob("*.out"))
    finally:
        for one in {id(n): n for n in (carrier, first, new) if n is not None}.values():
            one.close()
            (tmp_path / f"said-{one.dir.name}.out").write_text("\n".join(one.said))
        model.shutdown()
        held.close()
        if nodes is not None:
            nodes.close()
        d.close()


def _signs(net, new: Newcomer) -> bool:
    own = json.loads((new.dir / "node" / "config" / "priv_validator_key.json").read_text())["address"]
    return own in net.block(net.height(0))["signers"]


def _until_it_has_done_a_role(d: Deployment, tasks, log) -> None:  # noqa: F811
    seen = []
    for task in tasks[:12]:
        r = d.fed.workflow.run(task)
        wf = d.fed.registry.any_workflow(r.workflow_id)
        seen.append((r.status, dict(r.roles), wf.withdrawals))
        did = [e["entry"]["payload"] for e in d.fed.registry.machine.entries if e["entry"]["operation"] == "recordCheckpoint"]
        if any("newcomer-node" in json.dumps(c) for c in did):
            return
    raise AssertionError(f"the newcomer's node did nothing in 12 workflows: {seen}\n{log()}")
