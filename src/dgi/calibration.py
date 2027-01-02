"""Hidden calibration sets: committed before they run, revealed after (ADR 0001 §17).

A *supplier* (any party with a key) prepares a set of tasks in private, for example
from a benchmark generator with a seed it does not announce. Before any of them runs,
it records a **commitment** in the ledger: a hash of the set's task hashes and a secret
salt. The tasks are then registered as ordinary workflows, by any requester, mixed
with live work; nothing in the ledger marks them. Once every one of them has run, the
supplier **reveals** the salt and the task hashes. Anyone can then check, from the
ledger alone, that

* the commitment was recorded before any workflow on those tasks was registered, and
  no workflow on them was registered earlier, so the ledger shows they were not seen
  before the commitment;
* the set was not revealed until every one of its tasks had run;
* the revealed set is the committed one.

The registry then labels those workflows with the set, so reports can name the
calibration set that built a node's records (ADR 0001 §14.8.3, item 5).

What it cannot show: that the supplier did not leak the tasks outside the ledger.

**Sealed answers** (ADR 0001 §18). A set can also seal each task's reference answer:
the commitment then covers the full tasks, answers included, and the reveal publishes
them. After the reveal, anyone holding the nodes' answers (the artifacts the ledger's
checkpoints point to) records ``scoreCalibration`` for a workflow on a task without an
objective check. The registry checks each answer against the content hash its node
signed in the ledger, scores it against the sealed reference, and counts the result in
the records, as if the task had had a complete check.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .canonical import hash_value
from .keys import KeyPair
from .operations import read_contribution
from .tasks import Task

MAX_SET_SIZE = 10_000


def task_hash(task: Task) -> str:
    """The hash a workflow registration records for its task (``registerWorkflow.task_hash``)."""
    return hash_value(task.public_view())


def sealed_task(task: Task) -> dict[str, Any]:
    """What a sealed set reveals for one task: the task as nodes saw it, plus its checks and answer."""
    return {"task_id": task.task_id, "kind": task.kind, "prompt": task.prompt,
            "answer_format": task.answer_format, "verifier": task.verifier, "reference": task.reference}


def commitment(set_id: str, salt: str, task_hashes: Iterable[str],
               sealed_tasks: dict[str, Any] | None = None) -> str:
    value: dict[str, Any] = {"set_id": set_id, "salt": salt, "task_hashes": sorted(task_hashes)}
    if sealed_tasks is not None:  # sets without sealed answers keep the §17 commitment unchanged
        value["sealed_tasks"] = {h: hash_value(t) for h, t in sealed_tasks.items()}
    return hash_value(value)


def build_commit(network_id: str, *, set_id: str, supplier_id: str, key: KeyPair, salt: str,
                 task_hashes: list[str], sealed_tasks: dict[str, Any] | None = None) -> dict[str, Any]:
    body = {"network_id": network_id, "set_id": set_id, "supplier_id": supplier_id,
            "supplier_public_key": key.public, "commitment": commitment(set_id, salt, task_hashes, sealed_tasks),
            "count": len(set(task_hashes))}
    return {"body": body, "signature": key.sign(network_id, "commitCalibration", body)}


def build_reveal(network_id: str, *, set_id: str, supplier_id: str, key: KeyPair, salt: str,
                 task_hashes: list[str], sealed_tasks: dict[str, Any] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"network_id": network_id, "set_id": set_id, "supplier_id": supplier_id, "salt": salt,
                            "task_hashes": sorted(set(task_hashes))}
    if sealed_tasks is not None:
        body["sealed_tasks"] = sealed_tasks
    return {"body": body, "signature": key.sign(network_id, "revealCalibration", body)}


def seal(tasks: list[Task], *, set_id: str, supplier_id: str, sealed: bool = False) -> dict[str, Any]:
    """A new secret for a calibration set: what the supplier keeps until it reveals.

    With ``sealed``, the secret also holds every task in full, reference answers included,
    so the reveal can publish them and nodes can be scored on tasks without a check (§18).
    """
    secret: dict[str, Any] = {"set_id": set_id, "supplier_id": supplier_id, "salt": secrets.token_hex(32),
                              "task_hashes": sorted({task_hash(t) for t in tasks})}
    if sealed:
        secret["sealed_tasks"] = {task_hash(t): sealed_task(t) for t in tasks}
    return secret


def score_answer(task: Task, answer: Any) -> bool | None:
    """Is a node's answer right against the sealed reference? None when it cannot be told.

    No answer (the node's provider failed) is not scored: it says nothing about what the
    model knows. An answer is right when it matches any accepted reference answer, wrong
    when it is told apart from all of them, and unscored otherwise.
    """
    from .verification import answers_equivalent

    if not isinstance(answer, str):
        return None
    ref = task.reference
    accepted = ref.get("accepted_answers") or [ref.get("answer")]
    results = [answers_equivalent(task, answer, a) for a in accepted if isinstance(a, str)]
    if any(r is True for r in results):
        return True
    if results and all(r is False for r in results):
        return False
    return None


def build_score(network_id: str, workflow_id: str, inputs: dict[str, Any], store: Any) -> dict[str, Any]:
    """``scoreCalibration`` for one workflow: its two solvers' answers, read from the artifact store.

    ``inputs`` are the workflow's synthesis inputs; each answer is sent exactly as stored,
    so the registry can check it against the content hash in the node's checkpoint.
    """
    return {"network_id": network_id, "workflow_id": workflow_id,
            "contents": {role: store.get(inputs[role]["content_hash"]).decode("utf-8")
                         for role in ("hypothesis", "derivation")}}


def save_secret(secret: dict[str, Any], key: KeyPair, path: Path) -> None:
    """Write the secret and the supplier's key, readable by the owner only. Never publish either."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(secret, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    path.chmod(0o600)
    key.save(path.with_suffix(path.suffix + ".key"))


def load_secret(path: Path) -> tuple[dict[str, Any], KeyPair]:
    return json.loads(path.read_text(encoding="utf-8")), KeyPair.load(path.with_suffix(path.suffix + ".key"))


def audit(registry: Any, store: Any, tasks: list[Task], set_id: str) -> dict[str, Any]:
    """Check a sealed set's scores against the evaluation harness's scoring of the same answers.

    The test fixed in docs/results/sealed-answers.md. For every workflow of the set it
    reads the two solvers' answers from the artifact store, scores them with the harness
    (:class:`dgi.eval.metrics.Scorer`, which never sees the ledger), and compares. It then
    rebuilds the review, contribution, pairing and co-failure records from the ledger's
    syntheses and the sealed scores, and compares them, whole, with the registry's. The
    conditions:

    1. the ledger replays (``verify_log``);
    2. every workflow of the set that has a synthesis is scored;
    3. no scored answer disagrees with the harness;
    4. the records hold exactly what the syntheses and the scores add.
    """
    from . import records as rec_mod
    from .eval.metrics import Scorer

    registry.verify_log()
    by_id = {t.task_id: t for t in tasks}
    scorer = Scorer(allow_code_execution=False)
    cset = registry.state.calibration_sets[set_id]
    in_set = set(cset["revealed"]["workflows"])
    totals = {"workflows": 0, "no_synthesis": 0, "scored": 0, "unscored": 0, "answers_scored": 0,
              "agree": 0, "disagree": 0, "unscored_no_answer": 0, "unscored_undecided": 0,
              "settled_by_synthesis": 0}
    disagreements: list[dict[str, Any]] = []
    expected: dict[str, Any] = {}

    # Retired workflows and their checkpoints are read from the archive (ADR 0007 Amendment 14).
    machine = registry.machine
    archived = {cp_id: cp for a in machine.archive.values() for cp_id, cp in a["checkpoints"].items()}

    def holders_of(wf: Any) -> dict[str, str]:
        inputs = wf.syntheses[0]["inputs"]
        cps = registry.state.checkpoints
        return {r: (cps.get(inputs[r]["checkpoint_id"]) or archived[inputs[r]["checkpoint_id"]])
                ["participants"][0]["node_id"] for r in ("hypothesis", "derivation", "review")}

    def bump(table: str, keys: tuple[str, ...], fields: tuple[str, ...], updates: list[str]) -> None:
        node = expected.setdefault(table, {})
        for k in keys[:-1]:
            node = node.setdefault(k, {})
        counters = node.setdefault(keys[-1], {f: 0 for f in fields})
        for u in updates:
            if u in rec_mod.SEALED_CONTRIBUTION_FIELDS:  # added together, once a sealed answer scores the node
                for f in rec_mod.SEALED_CONTRIBUTION_FIELDS:
                    counters.setdefault(f, 0)
            counters[u] = counters.get(u, 0) + 1

    # In ledger order: what every synthesis counted (the established Phase 1 rule).
    for wf in registry.all_workflows():
        if wf.syntheses:
            rec_mod.apply_synthesis(expected, task_kind=wf.requirements["task_kind"], holders=holders_of(wf),
                                    record=wf.syntheses[0]["record"])

    # Then what the sealed scores add, recounted here from the rule in ADR 0001 §18.
    for wid in sorted(in_set):
        wf = registry.any_workflow(wid)
        totals["workflows"] += 1
        if not wf.syntheses:
            totals["no_synthesis"] += 1
            continue
        if wf.sealed_score is None:
            totals["unscored"] += 1
            continue
        totals["scored"] += 1
        task, holders, kind = by_id[wf.body["task_id"]], holders_of(wf), wf.requirements["task_kind"]
        first = wf.syntheses[0]
        checks = {c["subject"]: c for c in first["record"]["objective_checks"]}
        settled = {r: rec_mod.definitive(checks[r]) for r in ("hypothesis", "derivation")}
        for role in ("hypothesis", "derivation"):
            answer = read_contribution(store.get(first["inputs"][role]["content_hash"]).decode("utf-8"))["answer"]
            sealed, harness = wf.sealed_score[role], scorer.is_correct(task, answer)
            if settled[role] is not None:
                totals["settled_by_synthesis"] += 1
            if sealed is None:
                totals["unscored_no_answer" if answer is None else "unscored_undecided"] += 1
                continue
            totals["answers_scored"] += 1
            if sealed == harness:
                totals["agree"] += 1
            else:
                totals["disagree"] += 1
                disagreements.append({"workflow_id": wid, "task_id": task.task_id, "role": role, "answer": answer,
                                      "sealed": sealed, "harness": harness})
            if settled[role] is None:
                bump("contribution", (holders[role], role, kind), rec_mod.CONTRIBUTION_FIELDS,
                     ["sealed_right" if sealed else "sealed_wrong"])
        right = {r: settled[r] if settled[r] is not None else wf.sealed_score[r] for r in ("hypothesis", "derivation")}
        if settled["hypothesis"] is None and right["hypothesis"] is not None:
            verdict = first["record"]["review"]["verdict"]
            outcome = ("unclear_on_right" if right["hypothesis"] else "unclear_on_wrong") if verdict == "unclear" \
                else ("false_rejections" if verdict == "reject" else "correct_accepts") if right["hypothesis"] \
                else ("correct_rejections" if verdict == "reject" else "missed_errors")
            bump("review", (holders["review"], kind), rec_mod.REVIEW_FIELDS, ["calibrated", outcome])
        h, d = right["hypothesis"], right["derivation"]
        if h is not None and d is not None and None in settled.values():
            for me, mine, theirs in (("hypothesis", h, d), ("derivation", d, h)):
                bump("pairing", (holders[me], kind), rec_mod.PAIRING_FIELDS,
                     ["pairs"] + (["won"] if mine and not theirs else ["lost"] if theirs and not mine else []))
            for me, other, mine, theirs in ((holders["hypothesis"], holders["derivation"], h, d),
                                            (holders["derivation"], holders["hypothesis"], d, h)):
                bump("co_failure", (me, other, kind), rec_mod.CO_FAILURE_FIELDS,
                     ["pairs"] + (["self_wrong"] if not mine else []) + (["other_wrong"] if not theirs else [])
                     + (["both_wrong"] if not mine and not theirs else []))

    tables = ("review", "contribution", "pairing", "co_failure")
    actual = registry.state.records
    mismatched = [t for t in tables if json.loads(json.dumps(actual.get(t, {}))) != expected.get(t, {})]
    per_node: dict[str, dict[str, int]] = {}
    for node, by_role in expected.get("contribution", {}).items():
        for by_kind in by_role.values():
            for c in by_kind.values():
                for f in ("sealed_right", "sealed_wrong"):
                    per_node.setdefault(node, {}).setdefault(f, 0)
                    per_node[node][f] += c.get(f, 0)
    for node, by_kind in expected.get("review", {}).items():
        for c in by_kind.values():
            for f in rec_mod.REVIEW_FIELDS[1:]:
                per_node.setdefault(node, {}).setdefault(f, 0)
                per_node[node][f] += c[f]
    for node, by_kind in expected.get("pairing", {}).items():
        per_node.setdefault(node, {})["pairs"] = sum(c["pairs"] for c in by_kind.values())
    conditions = {
        "ledger_replays": True,  # verify_log above raises otherwise
        "every_finished_workflow_scored": totals["unscored"] == 0 and totals["scored"] > 0,
        "agrees_with_harness": totals["disagree"] == 0 and totals["answers_scored"] > 0,
        "records_match_scores": not mismatched,
    }
    return {"set_id": set_id, "totals": totals, "conditions": conditions, "passed": all(conditions.values()),
            "mismatched_tables": mismatched, "per_node": dict(sorted(per_node.items())),
            "disagreements": disagreements[:50]}


def audit_markdown(result: dict[str, Any]) -> str:
    t, c = result["totals"], result["conditions"]
    lines = [f"# Sealed answers: set {result['set_id']} (ADR 0001 §18)", "",
             f"**{'PASSED' if result['passed'] else 'FAILED'}** — the test fixed in docs/results/sealed-answers.md.", "",
             "| Condition | Met |", "|---|---|"]
    names = {"ledger_replays": "1. The ledger replays (`verify_log`)",
             "every_finished_workflow_scored": "2. Every workflow of the set with a synthesis is scored",
             "agrees_with_harness": "3. No scored answer disagrees with the evaluation harness",
             "records_match_scores": "4. The records hold exactly what the syntheses and the scores add"}
    lines += [f"| {names[k]} | {'yes' if v else '**no**'} |" for k, v in c.items()]
    summary = (f"Workflows in the set: {t['workflows']} ({t['scored']} scored, {t['unscored']} not scored, "
               f"{t['no_synthesis']} without a synthesis). Answers scored: {t['answers_scored']}, agreeing with the "
               f"harness: {t['agree']}, disagreeing: {t['disagree']}. Not scored: {t['unscored_no_answer']} with no "
               f"answer, {t['unscored_undecided']} that could not be told right or wrong. Answers the synthesis "
               f"had already settled (a missing answer fails): {t['settled_by_synthesis']}."
               + (f" Records that differ: {', '.join(result['mismatched_tables'])}." if result["mismatched_tables"]
                  else ""))
    header = ("| Node | Right (sealed) | Wrong (sealed) | Reviews calibrated | Correct rejections | Missed errors | Correct accepts | "
              "False rejections | Unclear (right / wrong) | Pairs |")
    lines += ["", summary, "", header, "|---|---|---|---|---|---|---|---|---|---|"]
    for node, v in result["per_node"].items():
        lines.append(f"| {node} | {v.get('sealed_right', 0)} | {v.get('sealed_wrong', 0)} | {v.get('calibrated', 0)} | "
                     f"{v.get('correct_rejections', 0)} | {v.get('missed_errors', 0)} | {v.get('correct_accepts', 0)} | "
                     f"{v.get('false_rejections', 0)} | {v.get('unclear_on_right', 0)} / {v.get('unclear_on_wrong', 0)} | "
                     f"{v.get('pairs', 0)} |")
    if result["disagreements"]:
        lines += ["", "Disagreements (first 50):", ""]
        lines += [f"- {d['workflow_id']} ({d['task_id']}, {d['role']}): {d['answer']!r}, sealed {d['sealed']}, "
                  f"harness {d['harness']}" for d in result["disagreements"]]
    return "\n".join(lines) + "\n"
