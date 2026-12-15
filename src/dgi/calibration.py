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
    (:class:`dgi.eval.metrics.Scorer`, which never sees the ledger), and compares. It also
    recounts the records the scores must have added. The conditions:

    1. the ledger replays (``verify_log``);
    2. every workflow of the set that has a synthesis is scored;
    3. no scored answer disagrees with the harness;
    4. the records hold exactly what the scores add.
    """
    from .eval.metrics import Scorer
    from .records import REVIEW_FIELDS

    registry.verify_log()
    by_id = {t.task_id: t for t in tasks}
    scorer = Scorer(allow_code_execution=False)
    cset = registry.state.calibration_sets[set_id]
    totals = {"workflows": 0, "no_synthesis": 0, "scored": 0, "unscored": 0, "answers_scored": 0,
              "agree": 0, "disagree": 0, "unscored_no_answer": 0, "unscored_undecided": 0}
    disagreements: list[dict[str, Any]] = []
    expected: dict[str, dict[str, int]] = {}  # node -> sealed_right / sealed_wrong / calibrated / pairs
    reviews: dict[str, dict[str, int]] = {}

    def bump(node: str, field: str, table: dict[str, dict[str, int]] = expected) -> None:
        table.setdefault(node, {}).setdefault(field, 0)
        table[node][field] += 1

    for wid in cset["revealed"]["workflows"]:
        wf = registry.workflow(wid)
        totals["workflows"] += 1
        if not wf.syntheses:
            totals["no_synthesis"] += 1
            continue
        if wf.sealed_score is None:
            totals["unscored"] += 1
            continue
        totals["scored"] += 1
        task = by_id[wf.body["task_id"]]
        inputs = wf.syntheses[0]["inputs"]
        holders = {r: registry.state.checkpoints[inputs[r]["checkpoint_id"]]["participants"][0]["node_id"]
                   for r in ("hypothesis", "derivation", "review")}
        for role in ("hypothesis", "derivation"):
            answer = json.loads(store.get(inputs[role]["content_hash"])).get("answer")
            sealed, harness = wf.sealed_score[role], scorer.is_correct(task, answer)
            if sealed is None:
                totals["unscored_no_answer" if answer is None else "unscored_undecided"] += 1
                continue
            totals["answers_scored"] += 1
            bump(holders[role], "sealed_right" if sealed else "sealed_wrong")
            if sealed == harness:
                totals["agree"] += 1
            else:
                totals["disagree"] += 1
                disagreements.append({"workflow_id": wid, "task_id": task.task_id, "role": role, "answer": answer,
                                      "sealed": sealed, "harness": harness})
        if wf.sealed_score["hypothesis"] is not None:
            bump(holders["review"], "calibrated")
            verdict = wf.syntheses[0]["record"]["review"]["verdict"]
            right = wf.sealed_score["hypothesis"]
            field = ("unclear_on_right" if right else "unclear_on_wrong") if verdict == "unclear" else \
                ("false_rejections" if verdict == "reject" else "correct_accepts") if right else \
                ("correct_rejections" if verdict == "reject" else "missed_errors")
            bump(holders["review"], field, reviews)
        if None not in (wf.sealed_score["hypothesis"], wf.sealed_score["derivation"]):
            bump(holders["hypothesis"], "pairs")
            bump(holders["derivation"], "pairs")

    recorded: dict[str, dict[str, int]] = {}
    rec = registry.state.records
    for node, by_role in rec.get("contribution", {}).items():
        for counters in by_role.values():
            for kind_counters in counters.values():
                for f in ("sealed_right", "sealed_wrong"):
                    if kind_counters.get(f):
                        recorded.setdefault(node, {}).setdefault(f, 0)
                        recorded[node][f] += kind_counters[f]
    for node, kinds in rec.get("review", {}).items():
        for counters in kinds.values():
            if counters["calibrated"]:
                recorded.setdefault(node, {}).setdefault("calibrated", 0)
                recorded[node]["calibrated"] += counters["calibrated"]
    for node, kinds in rec.get("pairing", {}).items():
        for counters in kinds.values():
            if counters["pairs"]:
                recorded.setdefault(node, {}).setdefault("pairs", 0)
                recorded[node]["pairs"] += counters["pairs"]
    recorded_reviews: dict[str, dict[str, int]] = {}
    for node, kinds in rec.get("review", {}).items():
        for counters in kinds.values():
            for f in REVIEW_FIELDS[2:]:  # the outcomes of a calibrated review
                if counters[f]:
                    recorded_reviews.setdefault(node, {}).setdefault(f, 0)
                    recorded_reviews[node][f] += counters[f]
    conditions = {
        "ledger_replays": True,  # verify_log above raises otherwise
        "every_finished_workflow_scored": totals["unscored"] == 0 and totals["scored"] > 0,
        "agrees_with_harness": totals["disagree"] == 0 and totals["answers_scored"] > 0,
        "records_match_scores": recorded == expected and recorded_reviews == reviews,
    }
    return {"set_id": set_id, "totals": totals, "conditions": conditions, "passed": all(conditions.values()),
            "per_node": {n: {**expected.get(n, {}), **reviews.get(n, {})} for n in sorted(set(expected) | set(reviews))},
            "disagreements": disagreements[:50]}


def audit_markdown(result: dict[str, Any]) -> str:
    t, c = result["totals"], result["conditions"]
    lines = [f"# Sealed answers: set {result['set_id']} (ADR 0001 §18)", "",
             f"**{'PASSED' if result['passed'] else 'FAILED'}** — the test fixed in docs/results/sealed-answers.md.", "",
             "| Condition | Met |", "|---|---|"]
    names = {"ledger_replays": "1. The ledger replays (`verify_log`)",
             "every_finished_workflow_scored": "2. Every workflow of the set with a synthesis is scored",
             "agrees_with_harness": "3. No scored answer disagrees with the evaluation harness",
             "records_match_scores": "4. The records hold exactly what the scores add"}
    lines += [f"| {names[k]} | {'yes' if v else '**no**'} |" for k, v in c.items()]
    summary = (f"Workflows in the set: {t['workflows']} ({t['scored']} scored, {t['unscored']} not scored, "
               f"{t['no_synthesis']} without a synthesis). Answers scored: {t['answers_scored']}, agreeing with the "
               f"harness: {t['agree']}, disagreeing: {t['disagree']}. Not scored: {t['unscored_no_answer']} with no "
               f"answer, {t['unscored_undecided']} that could not be told right or wrong.")
    header = ("| Node | Right | Wrong | Reviews calibrated | Correct rejections | Missed errors | Correct accepts | "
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
