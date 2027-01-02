"""The command line interface, ``dgi``. ``dgi --help`` lists the commands, and ``dgi <command> --help`` explains one."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .config import ProvenanceChanged, build_federation, load_config
from .local_registry import LocalRegistry
from .registry import RegistryError
from .tasks import load_tasks


def _replay(cfg, args, extra=None):
    """Replay providers if ``--replay`` was given, else None. Exits with a message on a bad cache.

    ``extra`` lists further recordings whose answers are served too (``--warm-up-replay``).
    """
    if not getattr(args, "replay", None):
        return None
    from .replay import CacheMismatch, replay_providers

    try:
        return replay_providers(cfg, Path(args.replay), extra_dirs=tuple(Path(d) for d in extra or ()))
    except (CacheMismatch, FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        raise SystemExit(2)


def _build(cfg, tasks, args):
    if getattr(args, "acceptance", None):  # ADR 0003: the requester's acceptance policy for this run
        import dataclasses

        try:
            cfg = dataclasses.replace(cfg, selection=dataclasses.replace(cfg.selection, acceptance=args.acceptance))
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return None
    try:
        return build_federation(cfg, tasks, state_dir=Path(args.state_dir) if args.state_dir else None,
                                accept_provenance_change=args.accept_provenance_change,
                                providers=_replay(cfg, args))
    except ProvenanceChanged as e:
        print(f"error: {e}", file=sys.stderr)
        return None


def _cmd_run(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    tasks = load_tasks(Path(args.tasks))
    selected = [t for t in tasks if t.task_id in set(args.task_id)] if args.task_id else tasks
    if not selected:
        print("no matching tasks", file=sys.stderr)
        return 2
    fed = _build(cfg, tasks, args)
    if fed is None:
        return 2
    for task in selected:
        result = fed.workflow.run(task)
        print(json.dumps({"workflow_id": result.workflow_id, "checkpoints": result.checkpoint_ids,
                          "record": result.record}, indent=2, ensure_ascii=False))
    fed.registry.verify_log()
    print(f"ledger height {fed.registry.height}, head {fed.registry.state.head_hash}", file=sys.stderr)
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    from .eval import run_eval, to_markdown

    cfg = load_config(Path(args.config))
    tasks = load_tasks(Path(args.tasks))
    fed = _build(cfg, tasks, args)
    if fed is None:
        return 2
    progress_path = Path(args.out) / "progress.jsonl" if args.out else None
    if args.max_tasks is not None and progress_path is None:
        print("--max-tasks needs --out (progress is saved there between runs)", file=sys.stderr)
        return 2
    report = run_eval(fed, tasks, progress=lambda t: print(f"  {t}", file=sys.stderr, flush=True),
                      progress_path=progress_path, max_tasks=args.max_tasks)
    md = to_markdown(report)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (out / "report.md").write_text(md, encoding="utf-8")
        print(f"wrote {out / 'report.json'} and {out / 'report.md'}", file=sys.stderr)
    print(md)
    return 0


def _cmd_experiment(args: argparse.Namespace) -> int:
    from .eval.experiment import CONFIGURATIONS, experiment_markdown, run_experiment

    cfg = load_config(Path(args.config))
    if args.acceptance:  # ADR 0003: every configuration registers this policy
        cfg = dataclasses.replace(cfg, selection=dataclasses.replace(cfg.selection, acceptance=args.acceptance))
    tasks = load_tasks(Path(args.tasks))
    configs = tuple(c.strip().upper() for c in args.configurations.split(",") if c.strip())
    bad = [c for c in configs if c not in CONFIGURATIONS]
    if bad or not configs:
        print(f"unknown configuration(s) {bad}; choose from {', '.join(CONFIGURATIONS)}", file=sys.stderr)
        return 2
    warm = load_tasks(Path(args.warm_up_tasks)) if args.warm_up_tasks else None
    if args.warm_up_replay and not (args.replay and warm):
        print("--warm-up-replay needs --replay and --warm-up-tasks", file=sys.stderr)
        return 2
    report = run_experiment(cfg, tasks, seeds=args.seeds, first_seed=args.first_seed, configurations=configs,
                            progress=lambda t: print(f"  {t}", file=sys.stderr, flush=True),
                            providers=_replay(cfg, args, extra=args.warm_up_replay), warm_tasks=warm)
    md = experiment_markdown(report)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "experiment.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (out / "experiment.md").write_text(md, encoding="utf-8")
        print(f"wrote {out / 'experiment.json'} and {out / 'experiment.md'}", file=sys.stderr)
    print(md)
    return 0


def _cmd_record(args: argparse.Namespace) -> int:
    from .replay import CacheMismatch, cache_path, carry_answers, plan_size, record

    cfg = load_config(Path(args.config))
    tasks = load_tasks(Path(args.tasks))
    if args.answers_from:
        started = [n.spec.node_id for n in cfg.nodes if cache_path(Path(args.cache), n.spec.node_id).exists()]
        if not started:
            try:
                carried = carry_answers(cfg, Path(args.answers_from), Path(args.cache))
            except (CacheMismatch, FileNotFoundError, FileExistsError, ValueError) as e:
                print(f"error: {e}", file=sys.stderr)
                return 2
            print(f"carried {sum(carried.values())} recorded answers from {args.answers_from}; "
                  "only the reviews are asked of the models", file=sys.stderr)
        elif len(started) < len(cfg.nodes):
            print(f"error: {args.cache} holds a partial recording ({', '.join(started)}); "
                  "use a new directory", file=sys.stderr)
            return 2
        else:
            print(f"{args.cache} already holds the carried answers: resuming", file=sys.stderr)
    print(f"recording up to {plan_size(cfg, tasks, args.baseline_samples, code_tasks=args.code_tasks)} calls into "
          f"{args.cache} "
          "(answers already recorded are skipped)", file=sys.stderr)
    try:
        stats = record(cfg, tasks, Path(args.cache), baseline_samples=args.baseline_samples,
                       progress=lambda t: print(f"  {t}", file=sys.stderr, flush=True),
                       stop_after=None if args.stop_after is None else args.stop_after * 60,
                       code_tasks=args.code_tasks)
    except CacheMismatch as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(stats, indent=2))
    if not stats["complete"]:
        print(f"stopped after {args.stop_after:g} minutes with {stats['calls_done']} of {stats['calls_planned']} "
              "calls recorded; run the same command again to continue", file=sys.stderr)
        return 3
    return 0


def _cmd_reviews(args: argparse.Namespace) -> int:
    from .eval.reviews import render_review_audit, review_audit

    cfg = load_config(Path(args.config))
    tasks = load_tasks(Path(args.tasks))
    try:
        audit = review_audit(cfg, tasks, Path(args.cache))
    except (FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    md = render_review_audit(audit)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "reviews.json").write_text(json.dumps(audit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (out / "reviews.md").write_text(md, encoding="utf-8")
        print(f"wrote {out / 'reviews.json'} and {out / 'reviews.md'}", file=sys.stderr)
    print(md)
    return 0


def _cmd_gating(args: argparse.Namespace) -> int:
    from .eval.gating import gating_comparison, render_gating

    cfg = load_config(Path(args.config))
    tasks = load_tasks(Path(args.tasks))
    try:
        result = gating_comparison(cfg, tasks, Path(args.cache))
    except (FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    md = render_gating(result)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "gating.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (out / "gating.md").write_text(md, encoding="utf-8")
        print(f"wrote {out / 'gating.json'} and {out / 'gating.md'}", file=sys.stderr)
    print(md)
    return 0


def _cmd_third_solver(args: argparse.Namespace) -> int:
    """Would a third independent solver make agreement safer? (ADR 0003 §7.)"""
    from .eval.third import render_third_solver, third_solver

    cfg = load_config(Path(args.config))
    try:
        result = third_solver(cfg, load_tasks(Path(args.tasks)), Path(args.cache))
    except (FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    md = render_third_solver(result)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "third.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (out / "third.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


def _cmd_pair_ceiling(args: argparse.Namespace) -> int:
    """How much choosing the derivation partner could gain (ADR 0001 §19)."""
    from .eval.pairs import pair_ceiling, render_pair_ceiling

    cfg = load_config(Path(args.config))
    if bool(args.learn_tasks) != bool(args.learn_cache):
        print("error: --learn-tasks and --learn-cache go together", file=sys.stderr)
        return 2
    try:
        result = pair_ceiling(cfg, load_tasks(Path(args.tasks)), Path(args.cache),
                              learn_tasks=load_tasks(Path(args.learn_tasks)) if args.learn_tasks else None,
                              learn_cache=Path(args.learn_cache) if args.learn_cache else None)
    except (FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    md = render_pair_ceiling(result)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "pairs.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (out / "pairs.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


def _cmd_reparse(args: argparse.Namespace) -> int:
    from .replay import reparse

    try:
        stats = reparse(Path(args.cache), Path(args.out))
    except (ValueError, FileNotFoundError, FileExistsError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(stats, indent=2))
    print("Answers that changed or were recovered have not been reviewed yet: run `dgi record` with "
          f"--cache {args.out} to ask only for the missing reviews.", file=sys.stderr)
    return 0


def _cmd_calibration(args: argparse.Namespace) -> int:
    """Commit a hidden calibration set before it runs, reveal it after (ADR 0001 §17), score it (§18)."""
    from . import calibration
    from .keys import KeyPair

    path = Path(args.state_dir) / "registry.jsonl"
    try:
        reg = LocalRegistry(args.network_id, path)
        if args.action in ("commit", "reveal") and not args.secret:
            print(f"error: {args.action} needs --secret", file=sys.stderr)
            return 2
        secret_path = Path(args.secret or ".")
        if args.action == "commit":
            if not (args.tasks and args.set_id and args.supplier_id and args.config):
                print("error: commit needs --config, --tasks, --set-id and --supplier-id", file=sys.stderr)
                return 2
            if secret_path.exists():
                print(f"error: {secret_path} exists; a secret is never reused", file=sys.stderr)
                return 2
            tasks = load_tasks(Path(args.tasks))
            secret = calibration.seal(tasks, set_id=args.set_id, supplier_id=args.supplier_id, sealed=args.sealed)
            key = KeyPair.generate()
            # A supplier is registered by an operator (ADR 0007 §33.3 item 1): the operator of the
            # federation's requester, whose workflows will run the set. Building the federation, as
            # the run will, registers its nodes and requester first.
            cfg = load_config(Path(args.config))
            if cfg.network_id != args.network_id:
                print(f"error: {args.config} is for network {cfg.network_id}, not {args.network_id}", file=sys.stderr)
                return 2
            fed = build_federation(cfg, [], state_dir=Path(args.state_dir), providers=_replay(cfg, args))
            reg = fed.registry
            fed.register_supplier(args.supplier_id, key)
            reg.commit_calibration(calibration.build_commit(
                reg.network_id, set_id=secret["set_id"], supplier_id=secret["supplier_id"], key=key,
                salt=secret["salt"], task_hashes=secret["task_hashes"], sealed_tasks=secret.get("sealed_tasks")))
            calibration.save_secret(secret, key, secret_path)
            print(f"committed calibration set {secret['set_id']} ({len(secret['task_hashes'])} tasks) at height "
                  f"{reg.height}. Keep {secret_path} and {secret_path}.key private until you reveal.")
        elif args.action == "reveal":
            secret, key = calibration.load_secret(secret_path)
            reg.reveal_calibration(calibration.build_reveal(
                reg.network_id, set_id=secret["set_id"], supplier_id=secret["supplier_id"], key=key,
                salt=secret["salt"], task_hashes=secret["task_hashes"], sealed_tasks=secret.get("sealed_tasks")))
            revealed = reg.state.calibration_sets[secret["set_id"]]["revealed"]
            print(f"revealed calibration set {secret['set_id']}: {len(revealed['workflows'])} workflows labelled, "
                  f"height {reg.height}" + (", answers unsealed" if "sealed_tasks" in secret else ""))
        elif args.action == "audit":  # the test in docs/results/sealed-answers.md
            from .artifacts import ArtifactStore

            if not (args.tasks and args.set_id):
                print("error: audit needs --tasks and --set-id", file=sys.stderr)
                return 2
            result = calibration.audit(reg, ArtifactStore(Path(args.state_dir) / "artifacts"),
                                       load_tasks(Path(args.tasks)), args.set_id)
            md = calibration.audit_markdown(result)
            if args.out:
                out = Path(args.out)
                out.mkdir(parents=True, exist_ok=True)
                (out / "sealed.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                                                 encoding="utf-8")
                (out / "sealed.md").write_text(md, encoding="utf-8")
            print(md)
            return 0 if result["passed"] else 1
        else:  # score: needs only the ledger and the artifact store, not the secret
            from .artifacts import ArtifactStore

            store = ArtifactStore(Path(args.state_dir) / "artifacts")
            scored = skipped = 0
            for wf in list(reg.state.workflows.values()):  # a retired workflow can no longer be scored
                cset = reg.state.calibration_sets.get(wf.calibration_set or "", {})
                sealed = cset.get("sealed_tasks") or {}
                task = sealed.get(wf.body["task_hash"])
                if task is None or task["verifier"].get("type") != "none" or not wf.syntheses \
                        or wf.sealed_score is not None:
                    continue
                inputs = wf.syntheses[0]["inputs"]
                if not all(store.has(inputs[r]["content_hash"]) for r in ("hypothesis", "derivation")):
                    skipped += 1
                    continue
                reg.score_calibration(calibration.build_score(reg.network_id, wf.workflow_id, inputs, store))
                scored += 1
            print(f"scored {scored} workflows against sealed answers"
                  + (f"; {skipped} skipped: their answers are not in {store.root}" if skipped else ""))
    except (RegistryError, FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def _cmd_reconcile(args: argparse.Namespace) -> int:
    """Judge a gateway's log against the ledger beside it (ADR 0010 §3 item 9)."""
    from .config import GATEWAY_ID, gateway_log
    from .consensus import Genesis
    from .gateway import GatewayPolicy, reconcile
    from .gateway.log import parse_lines
    from .orderer import BlockStore

    state = Path(args.state_dir)
    path, blocks = gateway_log(state, GATEWAY_ID), state / "registry.blocks.sqlite"
    for needed in (path, blocks):
        if not needed.exists():
            print(f"no {needed}", file=sys.stderr)
            return 2
    try:
        lines, _ = parse_lines(path.read_bytes(), path.name)
        # The policy the log was opened with. Its hash is printed: whoever relies on the report compares it
        # with the policy they agreed to. None: the policies on the ledger (ADR 0011), read from the blocks.
        document = lines[0]["event"]["body"]["policy"]
        policy = None if document is None else GatewayPolicy.from_dict(document)
        report = reconcile(Genesis(args.network_id), BlockStore(blocks, args.network_id, "application").records(),
                           policy, {GATEWAY_ID: lines})
    except (ValueError, LookupError, TypeError, RuntimeError) as e:
        print(f"INVALID: {e}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    bad = report["outcomes"]["violation"] or report["outcomes"]["disputed"] or report["limits_exceeded"] \
        or report["malformed_events"] or report["anchor_faults"] \
        or any(n["outcome"] in ("violation", "disputed") for n in report["notices"])
    return 1 if bad else 0


def _report(args: argparse.Namespace, make: Any) -> int:
    """Print what ``make(genesis, blocks, policy, logs)`` returns, for a ledger and its gateways' logs. 1 if it flags
    anything."""
    from .config import GATEWAY_ID, gateway_log
    from .consensus import Genesis
    from .gateway import GatewayPolicy
    from .gateway.log import parse_lines
    from .orderer import BlockStore

    if bool(args.state_dir) == bool(args.genesis) or bool(args.genesis) != bool(args.blocks) \
            or args.state_dir and (args.log or not args.network_id):
        print("give --state-dir and --network-id, or --genesis and --blocks with a --log for each gateway", file=sys.stderr)
        return 2
    try:
        if args.genesis:
            from .cometbft.app import load_genesis
            genesis, blocks = load_genesis(Path(args.genesis)), Path(args.blocks)
            paths = {gid: Path(path) for gid, _, path in (x.partition("=") for x in args.log or ())}
        else:
            state = Path(args.state_dir)
            genesis, blocks = Genesis(args.network_id), state / "registry.blocks.sqlite"
            path = gateway_log(state, GATEWAY_ID)
            paths = {GATEWAY_ID: path} if path.exists() else {}
        for needed in (blocks, *paths.values()):
            if not needed.is_file():
                print(f"no {needed}", file=sys.stderr)
                return 2
        logs = {gid: parse_lines(path.read_bytes(), path.name)[0] for gid, path in paths.items()}
        document = next((lines[0]["event"]["body"]["policy"] for lines in logs.values() if lines), None)
        policy = None if document is None else GatewayPolicy.from_dict(document)
        report = make(genesis, BlockStore(blocks, genesis.chain_id, "application", genesis.start).records(), policy, logs)
        if genesis.branch is not None:  # beside the report's hash: the name it covers has the record's in it (ADR 0017)
            report = {**report, "branch_of": dataclasses.asdict(genesis.branch.ancestor)}
    except ModuleNotFoundError as e:
        print(f"error: {e}: install the cometbft extra (pip install -e '.[cometbft]')", file=sys.stderr)
        return 1
    except (OSError, ValueError, LookupError, TypeError, RuntimeError) as e:
        print(f"INVALID: {e}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report.get("flags") else 0


def _cmd_incidents(args: argparse.Namespace) -> int:
    """What was done for each incident, from the blocks and the gateways' logs (ADR 0012 §3.2 item 10)."""
    from .incident_report import incidents

    return _report(args, incidents)


def _cmd_availability(args: argparse.Namespace) -> int:
    """How many copies the logs show of each artifact of an open workflow (ADR 0013 §3.2 item 12)."""
    from .gateway.availability import availability

    def make(genesis: Any, blocks: Any, policy: Any, logs: Any) -> dict[str, Any]:
        if policy is not None:
            raise ValueError("copies are asked for by a policy on the ledger, and these gateways had a document")
        return availability(genesis, blocks, logs)

    return _report(args, make)


def _cmd_admissions(args: argparse.Namespace) -> int:
    """Who applied to become a validator, and what came of it (ADR 0015 §3.1 item 9)."""
    from .admissions_report import admissions

    return _report(args, lambda genesis, blocks, policy, logs: admissions(genesis, blocks))


def _cmd_version(args: argparse.Namespace) -> int:
    """What a proposal of a new version names, for this release (ADR 0016 §3.3 item 18)."""
    from . import __version__, environment, versions

    print(json.dumps({"release": __version__, "knows": {n: list(hashes) for n, hashes in versions.KNOWN.items()},
                      "source_hash": versions.RUNNING, "environment": environment.pinned(), "installed_otherwise": environment.not_as_made_for(),
                      "checkers": {"packages": environment.CHECKERS, "installed_otherwise": environment.checker_not_as_made_for()}},
                     indent=2, sort_keys=True))
    return 0


def _cmd_governance(args: argparse.Namespace) -> int:
    """Who takes part in governance, the rules in force and the changes proposed, and how everybody voted (ADR 0016 §3.5)."""
    from .governance_report import governance

    return _report(args, lambda genesis, blocks, policy, logs: governance(genesis, blocks))


def _cmd_presidium(args: argparse.Namespace) -> int:
    """Who holds the seven offices, what they said, and who answered (ADR 0018 §3.2 item 15)."""
    from .presidium_report import presidium

    return _report(args, lambda genesis, blocks, policy, logs: presidium(genesis, blocks))


def _cmd_treasury(args: argparse.Namespace) -> int:
    """How many coins there are and where, what was paid for work, and what the treasury paid to whom (ADR 0019 §3.2 and §3.3)."""
    from .treasury_report import treasury

    return _report(args, lambda genesis, blocks, policy, logs: treasury(genesis, blocks))


def _cmd_work(args: argparse.Namespace) -> int:
    """Every workflow, and what came of it (ADR 0018 §3.2 item 11)."""
    from .work_report import work

    return _report(args, lambda genesis, blocks, policy, logs: work(genesis, blocks))


def _cmd_contributions(args: argparse.Namespace) -> int:
    """What each owner did in each period (ADR 0019 §3.1)."""
    from .contributions_report import contributions

    return _report(args, lambda genesis, blocks, policy, logs: contributions(genesis, blocks, args.period))


def _cmd_dependencies(args: argparse.Namespace) -> int:
    """What stops if everything that depends on one name fails (ADR 0014 §3.2 items 8 and 9)."""
    from .dependency_report import dependencies

    return _report(args, lambda genesis, blocks, policy, logs: dependencies(genesis, blocks, args.since))


def _cmd_verify(args: argparse.Namespace) -> int:
    path = Path(args.state_dir) / "registry.jsonl"
    if not path.exists():
        print(f"no registry at {path}", file=sys.stderr)
        return 2
    try:
        reg = LocalRegistry(args.network_id, path)  # loading replays and re-validates every entry
        reg.verify_log()
    except RegistryError as e:
        print(f"INVALID: {e}", file=sys.stderr)
        return 1
    print(f"OK: {reg.height} entries, {len(reg.state.nodes)} nodes, {len(reg.state.checkpoints)} checkpoints, "
          f"{len(reg.all_workflows())} registered workflows ({len(reg.machine.archive)} retired), "
          f"head {reg.state.head_hash}")
    if args.tasks:
        from .workflow import reproduce_checks

        result = reproduce_checks(reg, {t.task_id: t for t in load_tasks(Path(args.tasks))},
                                  allow_code_execution=args.code_execution)
        print(f"objective checks run again: {result['workflows']} workflows, "
              f"{len(result['mismatches'])} recorded outcomes that differ")
        if result["mismatches"]:
            for m in result["mismatches"][:20]:
                print(f"  {m['workflow_id']} {m['role']}: recorded {m['recorded']}, reproduced {m['reproduced']}",
                      file=sys.stderr)
            return 1
    sets = reg.state.calibration_sets
    if sets:
        revealed = {k: v for k, v in sets.items() if v["revealed"]}
        print(f"calibration sets: {len(sets)} committed, {len(revealed)} revealed"
              + "".join(f"; {k}: {len(v['revealed']['workflows'])} workflows" for k, v in sorted(revealed.items())))
        scored = sum(1 for wf in reg.all_workflows() if wf.sealed_score is not None)
        if scored:
            print(f"{scored} scored on sealed answers")
    return 0


def _acceptance_flag(p: argparse.ArgumentParser) -> None:
    from .acceptance import POLICIES

    p.add_argument("--acceptance", choices=sorted(POLICIES),
                   help="the acceptance policy the workflows register (ADR 0003); default: the config's [selection] "
                        "acceptance, or 'default'")


def _replay_flag(p: argparse.ArgumentParser) -> None:
    p.add_argument("--replay", metavar="CACHE_DIR",
                   help="serve answers recorded by `dgi record` instead of calling the models")


def _provenance_flag(p: argparse.ArgumentParser) -> None:
    p.add_argument("--accept-provenance-change", action="store_true",
                   help="if a node's prompts, settings, software or dependencies changed since it was registered "
                        "in --state-dir, record the change in the ledger as a new provenance version")


def _cmd_check_weights(args) -> int:
    from .weights import check_weights

    text = Path(args.listing).read_text(encoding="utf-8") if args.listing else sys.stdin.read()
    result = check_weights(load_config(Path(args.config)), text)
    for line in result.matched:
        print(f"ok        {line}")
    for line in result.unchecked:
        print(f"unchecked {line}")
    for line in result.problems:
        print(f"MISMATCH  {line}")
    return 0 if result.ok else 1


def _cmd_check_sandbox(args: argparse.Namespace) -> int:
    from .verification import code_pytest

    ok, reason = code_pytest.sandbox_status()
    if not ok:
        print(f"not available: {reason}")
        return 1
    result = code_pytest.run_tests(_SANDBOX_PROBE, _SANDBOX_PROBE_TESTS, label="sandbox-check")
    print(f"{'ok' if result.outcome == 'passed' else 'not isolated'}: {result.detail}")
    return 0 if result.outcome == "passed" else 1


# Run inside the sandbox by `dgi check-sandbox`: the network and the checker's own files must be out of reach.
_SANDBOX_PROBE = "import os\nCHECKER_DIR = os.path.dirname(os.path.abspath(__file__))\n"
_SANDBOX_PROBE_TESTS = """import os, socket, sys

def test_no_network():
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=3)
    except OSError:
        return
    raise AssertionError("the network is reachable")

def test_checker_files_hidden():
    assert not os.path.exists(CHECKER_FILES), "the checker's files are visible"

def test_system_read_only():
    try:
        open(os.path.join(os.path.dirname(sys.executable), "dgi-sandbox-write-test"), "w").close()
    except OSError:
        return
    raise AssertionError("the Python installation is writable")
"""
_SANDBOX_PROBE_TESTS = f"CHECKER_FILES = {str(Path(__file__).resolve().parent)!r}\n" + _SANDBOX_PROBE_TESTS


def _cmd_gateway_serve(args: argparse.Namespace) -> int:
    """Run one of the ledger's gateways (ADR 0011 §3.2), until it is told to stop or can't go on."""
    import signal

    from .do import unlock
    from .gateway.server import open_gateway

    try:
        host, _, port = args.listen.rpartition(":")
        service = open_gateway(
            args.gateway_id, genesis=Path(args.genesis), rpc=args.rpc, state_dir=Path(args.state_dir),
            log_key=unlock(args.log_key), tls_key=unlock(args.tls_key),
            listen=(host.strip("[]"), int(port)), witness=Path(args.witness) if args.witness else None)
    except ModuleNotFoundError as e:
        print(f"error: {e}: install the cometbft extra (pip install -e '.[cometbft]')", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as e:  # a damaged or rolled-back log among them
        print(f"error: {e}", file=sys.stderr)
        return 1
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: service.stopping.set())
    host, port = service.server.server_address[:2]
    print(f"gateway {args.gateway_id} listens on {host}:{port}", flush=True)
    why = service.start().wait()
    service.stop()
    if why is not None:
        print(f"gateway {args.gateway_id} stopped: {type(why).__name__}: {why}", file=sys.stderr)
    return 0 if why is None else 1


def _cmd_node_serve(args: argparse.Namespace) -> int:
    """Run one registered node (ADR 0012 §3.3 item 17), until it is told to stop or can't go on."""
    import signal

    from .do import unlock
    from .gateway.mail import open_node

    try:
        service = open_node(args.node_id, load_config(Path(args.config), least=1), genesis=Path(args.genesis), rpc=args.rpc,
                            key=unlock(args.key), tasks=load_tasks(Path(args.tasks)) if args.tasks else (),
                            ledger=Path(args.ledger) if args.ledger else None)
    except ModuleNotFoundError as e:
        print(f"error: {e}: install the cometbft extra (pip install -e '.[cometbft]')", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: service.stopping.set())
    print(f"node {args.node_id} follows {service.registry.network_id} at height {service.registry.height}", flush=True)
    try:
        service.run(args.every)
    except Exception as e:  # noqa: BLE001  (it ends the node, with the reason)
        print(f"node {args.node_id} stopped: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


def _until_told(stopping: Any) -> None:
    import signal

    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: stopping.set())


def _cmd_ask(args: argparse.Namespace) -> int:
    """Have a network's nodes do tasks (ADR 0020 §13). 1 if the checks of some still wait for checkers."""
    def run() -> int:
        import signal

        from .asking import Asker, open_registry, selection_of
        from .do import unlock

        tasks = [t for t in load_tasks(Path(args.tasks)) if not args.task_id or t.task_id in args.task_id]
        if not tasks:
            raise ValueError(f"{args.tasks} has no such task")
        selection, key = selection_of(Path(args.config) if args.config else None), unlock(args.key)
        asker = Asker(open_registry(Path(args.genesis), args.rpc, Path(args.ledger) if args.ledger else None), args.requester_id, key, selection)
        signal.signal(signal.SIGTERM, signal.default_int_handler)  # at once, wherever it is: started again it goes on from there
        try:
            return 1 if asker.run(tasks, Path(args.out), args.every) else 0
        except KeyboardInterrupt:
            print("stopped: the same command goes on with what was begun", file=sys.stderr)
            return 1
        finally:
            asker.close()
    return _errors(run)


def _cmd_checker_serve(args: argparse.Namespace) -> int:
    """Run one registered checker (ADR 0020 §13), until it is told to stop or can't go on."""
    def run() -> int:
        from . import environment
        from .asking import Checker, open_registry
        from .do import unlock

        environment.check_checker()
        config, key = load_config(Path(args.config), least=0), unlock(args.key)
        registry = open_registry(Path(args.genesis), args.rpc, Path(args.ledger) if args.ledger else None)
        checker = Checker(registry, args.checker_id, key, config)
        _until_told(checker.stopping)
        print(f"checker {args.checker_id} follows {registry.network_id} at height {registry.height}", flush=True)
        checker.run(args.every)
        registry.orderer.close()
        return 0
    return _errors(run)


def _cmd_trial(args: argparse.Namespace) -> int:
    """What a trial has shown (ADR 0020 §3.4), or this node's word for it."""
    def run() -> int:
        from .cometbft.app import load_genesis
        from .orderer import BlockStore
        from .trial_report import read_plan, trial, witness

        genesis, blocks = load_genesis(Path(args.genesis)), Path(args.blocks)
        plan = read_plan(json.loads(Path(args.plan).read_text(encoding="utf-8")))
        if not blocks.is_file():
            raise ValueError(f"no {blocks}")
        if args.trial_command == "witness":
            print(json.dumps(witness(genesis, blocks, plan["until"], args.operator_id), indent=2))
            return 0
        said = [json.loads(Path(w).read_text(encoding="utf-8")) for w in args.witness]
        report = trial(genesis, BlockStore(blocks, genesis.chain_id, "application", genesis.start).records(), plan, said)
        print(json.dumps(report, indent=2))
        return 1 if report["flags"] else 0
    return _errors(run)


def _cmd_beacon_relay(args: argparse.Namespace) -> int:
    """Relay the drand rounds a CometBFT network waits on (ADR 0009 §3 item 5): ask a node which
    rounds its network waits on (``/beacon``, the lowest 2C), fetch them from drand's relays, verify
    them against the chain in the node's genesis and submit them. Anyone may run it; with ``--every``
    it keeps running. Bounded as a validator's relay is (§11.11 item 2): a pass fetches at most 2C
    rounds, holds at most 2C, stops by its time budget, refetches no round it holds, and submits at
    most C rounds it has not submitted before, lowest first, so mempools hold no more than the next
    blocks take. A round counts as submitted only once a node has accepted it; a refusal, an RPC error
    or a failed connection leaves it to a later pass, and a full mempool ends the pass's submissions
    (§11.12)."""
    import base64
    import time
    import urllib.error
    import urllib.parse
    import urllib.request

    from .beacon import DrandChain, HttpRelay, RoundRelay, build_round, relays_from_env
    from .orderer import encode_operation

    def call(method: str, **params: str) -> dict:
        """The JSON-RPC reply: ``result`` or ``error``. An RPC error may come with an HTTP error status."""
        url = f"{args.rpc.rstrip('/')}/{method}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read())

    def get(method: str, **params: str) -> dict:
        reply = call(method, **params)
        if "result" not in reply:
            raise RuntimeError(f"{method}: {reply.get('error')}")
        return reply["result"]

    def submit(tx: str) -> tuple[bool, str, bool]:
        """Whether the node accepted ``tx`` (CheckTx code 0, or the transaction is already in its
        mempool's cache), why not, and whether its mempool is full (§11.12)."""
        try:
            reply = call("broadcast_tx_sync", tx="0x" + tx.encode("utf-8").hex())
        except (OSError, ValueError) as e:  # a failed connection, or a reply that is not JSON
            return False, f"not sent: {e}", False
        if "result" in reply:
            code = reply["result"].get("code", 0)
            log = reply["result"].get("log", "")
            return code == 0, f"check code {code}" + (f": {log}" if log else ""), False
        err = reply.get("error") or {}
        reason = f"{err.get('message', '')} {err.get('data', '')}".strip() or "an RPC error"
        if "already exists in cache" in reason:
            return True, "already in the node's mempool", False
        return False, reason, "mempool is full" in reason

    relay: RoundRelay | None = None
    submitted: set[int] = set()
    while True:
        try:
            answer = get("abci_query", path='"/beacon"')["response"]
            if answer.get("code"):  # no answer, not that there is no chain
                raise RuntimeError(answer.get("log"))
            value = answer.get("value")
        except (OSError, ValueError, RuntimeError) as e:
            if not args.every:
                raise
            print(f"the node's /beacon could not be read ({e}); trying again", file=sys.stderr)
            time.sleep(args.every)
            continue
        view = json.loads(base64.b64decode(value)) if value else None
        if view is None:
            print("this network names no drand chain: there is nothing to relay", file=sys.stderr)
            return 1
        cap = int(view["max_beacon_rounds_per_block"])
        rounds = sorted(int(r) for r in view["rounds"])[:2 * cap]
        if relay is None:
            chain = DrandChain.from_dict(view["chain"])
            relay = RoundRelay(chain, HttpRelay(chain, relays_from_env()))
        relay.max_fetch = relay.max_held = 2 * cap  # a vote can change it (ADR 0016)
        relay.keep_only(set(rounds))  # recorded rounds, or rounds no longer waited on, are dropped
        submitted &= set(rounds)
        relay.refresh(rounds, budget_s=args.budget)
        new = [r for r in sorted(relay.held()) if r not in submitted][:cap]
        held = relay.held()
        for round_ in new:
            tx = encode_operation(view["network_id"], "beaconRound", build_round(view["network_id"], round_, held[round_]))
            accepted, reason, full = submit(tx)
            if accepted:
                submitted.add(round_)
                print(f"round {round_}: submitted ({reason})")
                continue
            print(f"round {round_}: not accepted, to be tried again ({reason})", file=sys.stderr)
            if full:
                break  # the node takes no more for now
        if not args.every:
            return 0
        time.sleep(args.every)


def _cmd_branch(args: argparse.Namespace) -> int:
    """Plan, sign or check a branch of a network, from one's own copy of its ledger (ADR 0017 §3.3)."""
    from . import branching
    from .consensus import signers
    from .do import unlock
    from .orderer import BlockStore

    def write(path: Path, doc: dict[str, Any]) -> None:
        path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")

    try:
        from .cometbft.app import ANCESTOR_SNAPSHOT, load_genesis

        branch = None if args.branch_command == "plan" else load_genesis(Path(args.branch))
        if branch is not None and branch.branch is None:
            raise ValueError(f"{args.branch} is no branch's genesis")
        if args.branch_command == "collect":
            for other in args.copies:
                copy = load_genesis(Path(other))
                if copy.branch is None or copy.chain_id != branch.chain_id:
                    raise ValueError(f"{other} is another genesis: {copy.chain_id}")
                branch = branching.collect(branch, dict(copy.branch.signatures))
            write(Path(args.branch), branching.with_signatures(json.loads(Path(args.branch).read_text(encoding="utf-8")), branch))
            missing = [o for o in signers(branch) if o not in dict(branch.branch.signatures)]
            print(json.dumps({"network_id": branch.chain_id, "not_signed": missing}, indent=2))
            return 1 if missing else 0
        ancestor = load_genesis(Path(args.genesis))
        if not Path(args.blocks).is_file():
            raise ValueError(f"no {args.blocks}")
        store = BlockStore(Path(args.blocks), ancestor.chain_id, "application", ancestor.start)
        ledger = branching.read_copy(ancestor, store, args.height if branch is None else branch.start)
        if args.branch_command == "plan":
            choices = json.loads(Path(args.choices).read_text(encoding="utf-8"))
            branch, out = branching.plan(ledger, choices), Path(args.out)
            files = out / "genesis.json", out / ANCESTOR_SNAPSHOT
            if found := next((f for f in files if f.exists()), None):
                raise ValueError(f"{found} is there already")
            out.mkdir(parents=True, exist_ok=True)
            write(files[0], branching.cometbft_genesis(branch, json.loads(Path(args.genesis).read_text(encoding="utf-8")),
                                                       choices.get("genesis_time")))
            ledger.snapshot.save(files[1])
            print(json.dumps({"network_id": branch.chain_id, "branch_of": dataclasses.asdict(branch.branch.ancestor),
                              **branching.goes_along(branch, ledger)}, indent=2, sort_keys=True))
            return 0
        if args.branch_command == "sign":
            branch = branching.sign(branch, ledger, args.operator_id, unlock(args.key))
            write(Path(args.branch), branching.with_signatures(json.loads(Path(args.branch).read_text(encoding="utf-8")), branch))
            print(f"operator {args.operator_id} signed {branch.chain_id}")
            return 0
        report = branching.check(branch, ledger)
    except ModuleNotFoundError as e:
        print(f"error: {e}: install the cometbft extra (pip install -e '.[cometbft]')", file=sys.stderr)
        return 1
    except (OSError, ValueError, LookupError, TypeError, RuntimeError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report["problems"] else 0


def _cmd_validators(args: argparse.Namespace) -> int:
    """The validator report: the application's view of the set (``/validators``), with the network
    prefix each validator's declared CometBFT node is seen from (``net_info``). Off the ledger: a
    node's view of the network, which no two nodes need share."""
    import base64
    import urllib.parse
    import urllib.request

    from .consensus import ConsensusParams
    from .validators import network_prefix

    def get(method: str, **params: str) -> dict:
        url = f"{args.rpc.rstrip('/')}/{method}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
        with urllib.request.urlopen(url, timeout=10) as r:
            return json.loads(r.read())["result"]

    report = json.loads(base64.b64decode(get("abci_query", path='"/validators"')["response"]["value"]))
    if "branch_of" in report and not args.json:
        a = report["branch_of"]
        print(f"{report['network_id']}, a branch of {a['chain_id']} from block {a['height']}")
    peers = {p["node_info"]["id"]: p["remote_ip"] for p in get("net_info")["peers"]}
    cap = report["cap_permille"]
    total = report["total_power"]
    seen: dict[str, int] = {}
    for v in report["validators"]:
        ip = peers.get(v["p2p_id"]) if v["p2p_id"] else None
        v["network_prefix"] = network_prefix(ip) if ip else ""
        if v["power"] and v["network_prefix"]:
            seen[v["network_prefix"]] = seen.get(v["network_prefix"], 0) + v["power"]
    for prefix, p in sorted(seen.items()):
        if total and 1000 * p > cap * total:
            report["flags"].append(f"network_prefix {prefix} holds {p} of {total} power, above the cap of {cap} "
                                   "per thousand")
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    print(f"height {report['height']}: {len(report['validators'])} validators, total power {total}, "
          f"cap {cap} per thousand (default {ConsensusParams().max_operator_power_permille})")
    for v in report["validators"]:
        status = "on trial" if v["trial"] is not None and v["trial"]["result"] is None else v["status"]
        print(f"  {v['address'][:12]} {v['operator_id']:<24} {status:<9} power {v['power']:>6} "
              f"missed {v['missed']:>5} group {v['group'] or '-':<12} {v['evidence']:<10} hosting {','.join(v['dependencies'].get('hosting', ['?'])) or 'none':<12} "
              f"prefix {v['network_prefix'] or '-'}")
    for kind, table in report["shares"].items():
        print(f"by {kind}: " + ", ".join([f"{n} {s['permille']}" for n, s in table.items()] + (
            [f"undisclosed {report['undisclosed'][kind]['permille']}"] if kind in report["undisclosed"] else [])))
    for flag in report["flags"]:
        print(f"FLAG: {flag}")
    return 1 if report["flags"] else 0


def _errors(run: Callable[[], int]) -> int:
    """A command of one's own node or key: what is wrong with it in one line."""
    try:
        return run()
    except ModuleNotFoundError as e:
        print(f"error: {e}: install the cometbft extra (pip install -e '.[cometbft]')", file=sys.stderr)
    except (OSError, ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
    return 1


def _cmd_key_new(args: argparse.Namespace) -> int:
    """Make a key in a new file, locked with a password (ADR 0020 §3.1 item 1)."""
    import getpass

    from .keys import KeyPair, password_from_env, write_key, write_validator_key

    def run() -> int:
        if Path(args.file).exists():
            raise ValueError(f"{args.file} exists: no key is ever written over")
        if args.validator:  # CometBFT reads it, and knows no password
            write_validator_key(Path(args.file), key := KeyPair.generate())
            print(key.public)
            print(f"wrote {args.file}, as CometBFT keeps it, and open to whoever can read it. Only one machine may ever sign with it", file=sys.stderr)
            return 0
        password = None if args.no_password else password_from_env()
        if password is None and not args.no_password:
            if not sys.stdin.isatty():
                raise ValueError("no password: set DGI_KEY_PASSWORD_FILE, or leave the key open with --no-password")
            password = getpass.getpass("New password: ")
            if getpass.getpass("Again: ") != password:
                raise ValueError("the two passwords differ: no key was made")
        key = KeyPair.generate()
        write_key(Path(args.file), key, password)
        print(key.public)
        print(f"wrote {args.file}. Keep a copy of it somewhere else"
              + (": it is open to whoever can read it" if password is None else ", and the password: nobody can make either again"),
              file=sys.stderr)
        return 0
    return _errors(run)


def _cmd_genesis(args: argparse.Namespace) -> int:
    """Plan, sign or check the first genesis of a network (ADR 0020 §3.3)."""
    def run() -> int:
        from . import founding
        from .cometbft.app import load_genesis
        from .consensus import add_signatures, signers
        from .do import file_hash, unlock

        what, path = args.genesis_command, Path(args.out if args.genesis_command == "plan" else args.genesis)
        if what == "plan":
            if path.exists():
                raise ValueError(f"{path} is there already")
            chosen = Path(args.choices)
            genesis = founding.plan(json.loads(chosen.read_text(encoding="utf-8")), chosen.parent)
            founding.write(path, genesis)
            print(founding.describe(founding.check(genesis)))
            print(f"\nWrote {path}. Nobody has signed it yet: give it to everybody it names.")
            return 0
        genesis = load_genesis(path)
        if what == "collect":
            for other in args.copies:
                copy = load_genesis(Path(other))
                if copy.chain_id != genesis.chain_id or copy.founding is None:
                    raise ValueError(f"{other} is another genesis: {copy.chain_id}")
                genesis = add_signatures(genesis, dict(copy.founding.signatures))
            founding.write(path, genesis)
            missing = [o for o in signers(genesis) if o not in dict(genesis.founding.signatures)]
            print(f"Not signed yet: {', '.join(missing)}" if missing else
                  f"Everybody has signed {genesis.chain_id}.\nPublish {path} with its hash, in more than one place:\n{file_hash(str(path))}")
            return 1 if missing else 0
        report = founding.check(genesis, args.block_ms, tuple(Path(t) for t in args.text))
        if what == "check":
            print(json.dumps(report, indent=2, sort_keys=True) if args.json else founding.describe(report))
            return 1 if report["problems"] else 0
        print(founding.describe(report))
        if wrong := [p for p in report["problems"] if "hasn't signed" not in p]:
            raise ValueError("nothing was signed: " + "; ".join(wrong))
        print(f"\nYou sign all of this as operator {args.operator_id}. Your signature can't be taken back once others have it.")
        if not args.yes and input("Type yes: ").strip() != "yes":
            raise ValueError("nothing was signed")
        founding.write(path, founding.sign(genesis, args.operator_id, unlock(args.key)))
        print(f"Signed. Send {path} back to whoever collects the signatures.")
        return 0
    return _errors(run)


def _cmd_key_show(args: argparse.Namespace) -> int:
    from .keys import public_of

    def run() -> int:
        key, locked = public_of(Path(args.file))
        print(key)
        if locked:
            print("locked with a password", file=sys.stderr)
        return 0
    return _errors(run)


def _cmd_do(args: argparse.Namespace) -> int:
    from . import do

    return do.main(args)


def _cmd_setup(args: argparse.Namespace) -> int:
    def run() -> int:
        from .cometbft import home

        if (args.trust_height is None) != (args.trust_hash is None):
            raise ValueError("--trust-height and --trust-hash come together")
        made = home.setup(Path(args.home), Path(args.genesis), binary=home.find_binary(args.cometbft), genesis_hash=args.genesis_hash,
                          peers=tuple(args.peer), listen=args.listen, external=args.external_address, rpc_port=args.rpc_port,
                          trust=None if args.trust_height is None else (args.trust_height, args.trust_hash), servers=tuple(args.snapshot_server),
                          validator_key=None if args.validator_key is None else Path(args.validator_key))
        print(f"A node of network {made['network_id']} in {made['home']}")
        print(f"it says it is     {'public' if made['public'] else 'nothing about being public'}"
              + (f", and {made['signed_by']} operators signed it" if made["signed_by"] else ", and nobody signed it"))
        print(f"genesis           {made['genesis_hash']}")
        print(f"this release      {made['source_hash']}")
        print(f"CometBFT {made['cometbft_version']:<8} {made['cometbft_hash']} ({made['cometbft']})")
        print(f"the node's id     {made['node_id']}")
        print(f"validator's key   {made['validator_key_file']}")
        print("Compare the three hashes with those that the network publishes, from more than one place.")
        for wrong in made["environment_problems"]:
            print(f"before it can start: {wrong}", file=sys.stderr)
        return 1 if made["environment_problems"] else 0
    return _errors(run)


def _cmd_start(args: argparse.Namespace) -> int:
    def run() -> int:
        from .cometbft import home

        return home.start(Path(args.home), binary=home.find_binary(args.cometbft), snapshot_interval=args.snapshot_interval,
                          snapshot_keep=args.snapshot_keep, new_cometbft=args.new_cometbft, peers=tuple(args.peer))
    return _errors(run)


def _cmd_status(args: argparse.Namespace) -> int:
    """Whether one's own node, or its operator, needs anything; 1 if so (ADR 0020 §3.1 item 4)."""
    import time

    def run() -> int:
        from . import node_status
        from .cometbft import home
        from .cometbft.net import FullNode

        where = Path(args.home) if args.home else None
        address = args.node or (home.home_of(where) if where else node_status.RPC)
        try:
            facts = node_status.look(FullNode(address), args.operator, where, int(time.time() * 1000))
        except (OSError, RuntimeError, ValueError) as e:
            needed, facts = [f"No node answers at {address} ({e}): start it, or look at why it stopped."], None
        else:
            needed = node_status.needs(facts)
            if args.operator and facts["operator"] is None:
                needed.append(f"The ledger knows no operator {args.operator} as of height {facts['height']}.")
        if args.json:
            print(json.dumps({"needs": needed, "facts": facts}, indent=2))
        else:
            if facts is not None:
                print(node_status.summary(facts))
            print("\n".join(f"! {n}" for n in needed) or "Nothing needs you.")
        return 1 if needed else 0
    return _errors(run)


def _ledger_option(p: argparse.ArgumentParser) -> None:
    p.add_argument("--ledger", metavar="FILE", help="keep the blocks in this file, which no other process uses: without it they "
                                                    "stay in memory, and each start reads the whole chain again")


def _own_parsers(sub: Any, command: str | None) -> None:
    """What an operator needs for its key, its node and what it says (ADR 0020 §3.1)."""
    from . import do

    p = sub.add_parser("key", help="make a key, or show the public part of one")
    keys = p.add_subparsers(dest="key_command", required=True)
    p = keys.add_parser("new", help="a new key, in a new file that a password locks")
    p.add_argument("file")
    p.add_argument("--no-password", action="store_true", help="leave it open, for a program that starts by itself")
    p.add_argument("--validator", action="store_true", help="a validator's key, as CometBFT keeps it, for a genesis that names it before there is a node")
    p.set_defaults(func=_cmd_key_new)
    p = keys.add_parser("show", help="the public part, which others may have")
    p.add_argument("file")
    p.set_defaults(func=_cmd_key_show)

    def common(p: argparse.ArgumentParser) -> None:
        suppressed = argparse.SUPPRESS  # an option before the operation isn't undone by one left out after it
        p.add_argument("--node", default=suppressed, metavar="URL", help="your own node (http://127.0.0.1:26657)")
        p.add_argument("--offline", action="store_true", default=suppressed, help="ask no node, and write the operation with --out")
        p.add_argument("--network-id", default=suppressed, help="without a node: the network it is for")
        p.add_argument("--fields", default=suppressed, metavar="FILE", help="take the fields from a file that --fields-out wrote")
        p.add_argument("--fields-out", default=suppressed, metavar="FILE",
                       help="sign nothing: write the fields, for a machine with the key but no network. A key may be given as its public part")
        p.add_argument("--in", dest="in_file", default=suppressed, metavar="FILE", help="send what --out wrote")
        p.add_argument("--out", default=suppressed, metavar="FILE", help="write the signed operation and send nothing")
        p.add_argument("--yes", action="store_true", default=suppressed, help="don't ask before it is sent")
        p.add_argument("--wait", type=float, default=suppressed, metavar="SECONDS", help="how long to wait for its block (60)")

    p = sub.add_parser("do", help="make, show, sign and send an operation of yours")
    common(p)
    p.set_defaults(func=_cmd_do, operation=None, node="http://127.0.0.1:26657", offline=False, network_id=None, fields=None,
                   fields_out=None, in_file=None, out=None, yes=False, wait=60.0)
    operations = p.add_subparsers(dest="operation", metavar="OPERATION")
    if command == "do":  # fifty commands, each from its schema: only when one is asked for
        do.add_parser(operations, common)

    p = sub.add_parser("setup", help="make the directory of a node of your own, from a network's genesis")
    p.add_argument("--home", required=True, help="a new directory, for its keys and its ledger")
    p.add_argument("--genesis", required=True, help="the network's genesis.json")
    p.add_argument("--genesis-hash", help="refuse any other genesis than the one with this hash (sha256:...)")
    p.add_argument("--cometbft", help="the CometBFT program (DGI_COMETBFT_BIN, or cometbft on the path)")
    p.add_argument("--peer", action="append", default=[], metavar="ID@HOST:PORT", help="a node to connect to, as often as there are some")
    p.add_argument("--validator-key", metavar="FILE", help="a validator's key that the genesis names already (dgi key new --validator)")
    p.add_argument("--listen", default="0.0.0.0:26656", metavar="HOST:PORT", help="where other nodes reach it (0.0.0.0:26656)")
    p.add_argument("--external-address", metavar="HOST:PORT", help="the address to tell others, if it is another one")
    p.add_argument("--rpc-port", type=int, default=26657, help="where it answers you, on this machine only (26657)")
    p.add_argument("--trust-height", type=int, help="start from a snapshot: a height that you trust")
    p.add_argument("--trust-hash", help="the hash of the block there, asked of more than one operator")
    p.add_argument("--snapshot-server", action="append", default=[], metavar="HOST:PORT", help="a node's RPC address to check against; two or more")
    p.set_defaults(func=_cmd_setup)

    p = sub.add_parser("start", help="run your node")
    p.add_argument("--home", required=True)
    p.add_argument("--cometbft", help="the CometBFT program (DGI_COMETBFT_BIN, or cometbft on the path)")
    p.add_argument("--new-cometbft", action="store_true", help="you have built CometBFT again: run with this one from now on")
    p.add_argument("--peer", action="append", default=[], metavar="ID@HOST:PORT", help="from now on connect to these, in place of those before")
    p.add_argument("--snapshot-interval", type=int, help="offer a snapshot every this many heights")
    p.add_argument("--snapshot-keep", type=int, help="how many snapshots to keep")
    p.set_defaults(func=_cmd_start)

    p = sub.add_parser("status", help="whether your node, or its operator, needs anything; exit code 1 if so")
    p.add_argument("--home", help="the node's directory: its address, and the disk it is on")
    p.add_argument("--node", metavar="URL", help="its address, if it isn't in --home (http://127.0.0.1:26657)")
    p.add_argument("--operator", metavar="ID", help="also the terms and the votes of this operator")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_status)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dgi", description="DGI Federation: independent AI nodes that collaborate under shared rules, and the ledger that keeps them")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run", help="run the workflow on tasks")
    p.add_argument("--config", required=True)
    _acceptance_flag(p)
    p.add_argument("--tasks", required=True, help="JSONL task file")
    p.add_argument("--task-id", action="append", help="task id to run (repeatable; default: all)")
    p.add_argument("--state-dir", help="persist keys, ledger and artifacts here (default: in memory)")
    _provenance_flag(p)
    _replay_flag(p)
    p.set_defaults(func=_cmd_run)

    p = sub.add_parser("eval", help="compare the federation against single-model baselines")
    p.add_argument("--config", required=True)
    _acceptance_flag(p)
    p.add_argument("--tasks", required=True)
    p.add_argument("--out", help="directory for report.json, report.md and progress.jsonl; "
                                 "a run with the same --out resumes where the last one stopped")
    p.add_argument("--state-dir")
    p.add_argument("--max-tasks", type=int, help="run at most this many new tasks, then write the report")
    _provenance_flag(p)
    _replay_flag(p)
    p.set_defaults(func=_cmd_eval)

    p = sub.add_parser("experiment", help="compare role-assignment configurations A-G over many seeds (ADR 0001)")
    p.add_argument("--config", required=True, help="a pool config, e.g. configs/pool-mock.toml")
    _acceptance_flag(p)
    p.add_argument("--tasks", required=True)
    p.add_argument("--seeds", type=int, default=10, help="runs per randomised configuration (default 10)")
    p.add_argument("--first-seed", type=int, default=1,
                   help="the first seed: runs seeds FIRST_SEED to FIRST_SEED + SEEDS - 1, the same runs a longer "
                        "experiment gives for them (default 1)")
    p.add_argument("--configurations", default="A,B,C,D,E,F", help="comma-separated subset of A,B,C,D,E,F,G (G is not in the default)")
    p.add_argument("--out", help="directory for experiment.json and experiment.md")
    p.add_argument("--warm-up-tasks", metavar="PATH",
                   help="tasks every run works through first, unmeasured, so records start from them (ADR 0001 §14.7.6)")
    p.add_argument("--warm-up-replay", metavar="CACHE_DIR", action="append",
                   help="a recording of the warm-up tasks, served together with --replay (may be repeated)")
    _replay_flag(p)
    p.set_defaults(func=_cmd_experiment)

    p = sub.add_parser("record", help="record every answer and review any role draw could need, for --replay")
    p.add_argument("--config", required=True)
    p.add_argument("--tasks", required=True)
    p.add_argument("--cache", required=True, help="directory for one answer file per node; a rerun resumes")
    p.add_argument("--baseline-samples", type=int, default=3,
                   help="answers to record from the baseline node per task, for dgi eval's baselines (default 3)")
    p.add_argument("--answers-from", metavar="CACHE_DIR",
                   help="start from the answers (not the reviews) of an earlier recording, so only reviews are "
                        "recorded: for a review-prompt change, judged on exactly the same answers")
    p.add_argument("--stop-after", type=float, metavar="MINUTES",
                   help="stop cleanly before the next call after this many minutes (exit code 3); a rerun resumes")
    p.add_argument("--code-tasks", action="store_true",
                   help="also record the models' answers to code tasks when the config does not run code: nothing "
                        "is executed here, and they are checked later where the sandbox works (the 'Replay a recording' "
                        "workflow)")
    p.set_defaults(func=_cmd_record)

    p = sub.add_parser("reviews", help="score every review in a recording against the objective check")
    p.add_argument("--config", required=True)
    p.add_argument("--tasks", required=True)
    p.add_argument("--cache", required=True, help="the recorded answers and reviews")
    p.add_argument("--out", help="directory for reviews.json and reviews.md")
    p.set_defaults(func=_cmd_reviews)

    p = sub.add_parser("gating", help="compare ways of accepting an answer without the objective check (ADR 0002)")
    p.add_argument("--config", required=True)
    p.add_argument("--tasks", required=True)
    p.add_argument("--cache", required=True, help="the recorded answers and reviews")
    p.add_argument("--out", help="directory for gating.json and gating.md")
    p.set_defaults(func=_cmd_gating)

    p = sub.add_parser("reparse", help="parse recorded replies again with the current parser, into a new cache")
    p.add_argument("--cache", required=True, help="the recorded answers")
    p.add_argument("--out", required=True, help="a new directory for the reparsed answers")
    p.set_defaults(func=_cmd_reparse)

    p = sub.add_parser("check-weights", help="compare `ollama list` with the weights_hash each node declares")
    p.add_argument("--config", required=True)
    p.add_argument("--listing", help="a file with the output of `ollama list` (default: read it from stdin)")
    p.set_defaults(func=_cmd_check_weights)

    p = sub.add_parser("check-sandbox", help="check that model-written code can run in the bubblewrap sandbox here")
    p.set_defaults(func=_cmd_check_sandbox)

    p = sub.add_parser("calibration", help="commit a hidden calibration set before it runs, reveal it after "
                                           "(ADR 0001 §17), and score sealed answers (§18)")
    p.add_argument("action", choices=("commit", "reveal", "score", "audit"))
    p.add_argument("--state-dir", required=True)
    p.add_argument("--network-id", required=True)
    p.add_argument("--secret", help="commit, reveal: where the set's secret is written (commit) or read "
                                    "(reveal); keep it, and its .key file, private until the reveal")
    p.add_argument("--sealed", action="store_true",
                   help="commit: seal the tasks' reference answers too, so tasks without a check can be scored "
                        "after the reveal (ADR 0001 §18)")
    p.add_argument("--tasks", help="commit: the calibration tasks, as a task file; audit: the same file")
    p.add_argument("--set-id", help="commit: an identifier for the set; audit: the set to check")
    p.add_argument("--out", help="audit: write sealed.json and sealed.md here")
    p.add_argument("--supplier-id", help="commit: an identifier for the supplier, registered by the operator of "
                                         "the federation's requester (ADR 0007 §33.3 item 1)")
    p.add_argument("--config", help="commit: the federation config the set will run under")
    p.add_argument("--replay", help="commit: the recording the run will replay, so the nodes register as they will")
    p.set_defaults(func=_cmd_calibration)

    p = sub.add_parser("pair-ceiling", help="how much choosing the derivation partner could gain, from a recording "
                                            "(ADR 0001 §19)")
    p.add_argument("--config", required=True)
    p.add_argument("--tasks", required=True, help="the task set the recording was made on")
    p.add_argument("--cache", required=True, help="the recording (dgi record)")
    p.add_argument("--learn-tasks", help="another task set, to learn rescue from (as records carried over)")
    p.add_argument("--learn-cache", help="its recording")
    p.add_argument("--out", help="write pairs.json and pairs.md here")
    p.set_defaults(func=_cmd_pair_ceiling)

    p = sub.add_parser("third-solver", help="would a third independent solver make agreement safer? From a "
                                            "recording (ADR 0003 §7)")
    p.add_argument("--config", required=True)
    p.add_argument("--tasks", required=True, help="the task set the recording was made on")
    p.add_argument("--cache", required=True, help="the recording (dgi record)")
    p.add_argument("--out", help="write third.json and third.md here")
    p.set_defaults(func=_cmd_third_solver)

    p = sub.add_parser("verify-ledger", help="replay and re-validate a persisted registry")
    p.add_argument("--state-dir", required=True)
    p.add_argument("--network-id", required=True)
    p.add_argument("--tasks", help="also run every synthesis's objective checks again from the signed answers "
                                   "(ADR 0006); the registry takes their outcomes as recorded")
    p.add_argument("--code-execution", action="store_true", help="with --tasks: run model-written code checks")
    p.set_defaults(func=_cmd_verify)

    p = sub.add_parser("gateway-reconcile", help="judge the gateway's log in a state directory against its ledger "
                                                 "(ADR 0010); a config turns the gateway on with [gateway] enabled")
    p.add_argument("--state-dir", required=True)
    p.add_argument("--network-id", required=True)
    p.set_defaults(func=_cmd_reconcile)

    for name, about, func in (
            ("incidents", "what was done for each incident, from the blocks and the gateways' logs (ADR 0012)", _cmd_incidents),
            ("availability", ("how many copies there are of each artifact of an open workflow, from the blocks and the "
                              "gateways' logs (ADR 0013)"), _cmd_availability),
            ("admissions", ("who applied to become a validator, what was said about it, who voted how and who didn't, and "
                            "how each trial ended, from the blocks; exits with 1 if a seat is overdue (ADR 0015)"), _cmd_admissions),
            ("governance", ("who the members are and which of them count, who applied, the rules in force and "
                            "proposals to change them, and how everybody voted, from the blocks; exits with 1 if too few "
                            "count, or a change waits to take effect (ADR 0016)"), _cmd_governance),
            ("dependencies", ("what stops if a provider that operators depend on fails, from the blocks; exits with 1 if "
                              "anything does (ADR 0014)"), _cmd_dependencies),
            ("presidium", ("who holds the seven offices, the candidates and draws, and what each office said and who answered, "
                           "from the blocks; exits with 1 if a report was missed or names figures that the blocks don't give, or "
                           "nothing came of a call (ADR 0018)"), _cmd_presidium),
            ("work", ("every workflow and what came of it, from the blocks; exits with 1 if a result is disputed (ADR 0018)"),
             _cmd_work),
            ("treasury", ("how many coins there are and where, every account, what was paid for work, and every grant of the treasury with its votes, from "
                          "the blocks; exits with 1 if a grant waits to be paid (ADR 0019)"), _cmd_treasury),
            ("contributions", ("what each owner did in each period: work, requests, storage, votes on blocks and in governance, "
                               "from the blocks (ADR 0019)"), _cmd_contributions)):
        p = sub.add_parser(name, help=about)
        p.add_argument("--state-dir", help="a state directory: its ledger, and its gateway's log if it has one")
        p.add_argument("--network-id", help="with --state-dir")
        p.add_argument("--genesis", help="or a CometBFT network's genesis.json")
        p.add_argument("--blocks", help="with --genesis: a stopped node's application.sqlite, or a copy of it")
        if name == "dependencies":
            p.add_argument("--since", type=int, metavar="HEIGHT", help="also list what changed after this height")
            p.set_defaults(log=None)
        elif name == "contributions":
            p.add_argument("--period", type=int, metavar="BLOCKS", help="the length of a period (default: how often an office "
                                                                        "reports, by the genesis)")
            p.set_defaults(log=None)
        elif name in ("admissions", "governance", "presidium", "work", "treasury"):
            p.set_defaults(log=None)
        else:
            p.add_argument("--log", action="append", metavar="GATEWAY=FILE",
                           help="with --genesis: a gateway's log; repeat it")
        p.set_defaults(func=func)

    p = sub.add_parser("version", help="the versions of the rules that this release knows, the hash of its source, and its "
                                       "environment: what a proposal of a new version names (ADR 0016)")
    p.set_defaults(func=_cmd_version)

    p = sub.add_parser("gateway", help="an authorization gateway of the ledger, as a process of its own (ADR 0011)")
    p = p.add_subparsers(dest="gateway_command", required=True).add_parser(
        "serve", help="serve callers over TLS, following the gateway's own full CometBFT node")
    p.add_argument("--gateway-id", required=True, help="its id in the ledger's policy")
    p.add_argument("--genesis", required=True, help="the network's genesis.json")
    p.add_argument("--rpc", default="http://127.0.0.1:26657", help="the RPC address of the gateway's own full node, "
                                                                   "which it trusts")
    p.add_argument("--state-dir", required=True, help="its log and its artifacts: readable by the gateway's user only")
    p.add_argument("--log-key", required=True, help="the file of its log key")
    p.add_argument("--tls-key", required=True, help="the file of its TLS key")
    p.add_argument("--listen", required=True, help="host:port to listen on")
    p.add_argument("--witness", help="a file on another medium that holds the log's head (ADR 0010 §9)")
    p.set_defaults(func=_cmd_gateway_serve)

    p = sub.add_parser("node", help="a registered node, as a process of its own (ADR 0012)")
    p = p.add_subparsers(dest="node_command", required=True).add_parser(
        "serve", help="collect the node's work from the ledger's gateways, do it and record it: no port is opened")
    p.add_argument("--node-id", required=True, help="its id on the ledger, and in the config")
    p.add_argument("--config", required=True, help="the federation's TOML file: its entry for the node names the model")
    p.add_argument("--genesis", required=True, help="the chain's genesis.json")
    p.add_argument("--rpc", default="http://127.0.0.1:26657", help="the RPC address of the node's own full CometBFT "
                                                                   "node, which it trusts")
    p.add_argument("--key", required=True, help="the file with the node's key")
    _ledger_option(p)
    p.add_argument("--every", type=float, default=1.0, help="seconds between two looks for work")
    p.add_argument("--tasks", help="for the mock provider only: the task file with its canned answers")
    p.set_defaults(func=_cmd_node_serve)

    for name, about, func in (
            ("ask", "have a network's AI nodes do tasks, as a registered requester (ADR 0020 §13)", _cmd_ask),
            ("checker", "a registered checker, as a process of its own (ADR 0020 §13)", _cmd_checker_serve)):
        p = sub.add_parser(name, help=about)
        if name == "checker":
            p = p.add_subparsers(dest="checker_command", required=True).add_parser(
                "serve", help="attest the checks that the ledger can't decide by itself")
            p.add_argument("--checker-id", required=True, help="its id on the ledger")
            p.add_argument("--config", required=True, help="the file that it was registered with: whether it runs code, and where")
            p.add_argument("--every", type=float, default=1.0, help="seconds between two looks")
        else:
            p.add_argument("--requester-id", required=True, help="its id on the ledger")
            p.add_argument("--tasks", required=True, help="the tasks, one in JSON on each line. Everybody can read them")
            p.add_argument("--task-id", action="append", help="only this one; may be given again")
            p.add_argument("--config", help="a TOML file whose [selection] says how nodes are drawn, and how many blocks each has")
            p.add_argument("--out", required=True, help="one line for each task that is done. A task with a line isn't asked again")
            p.add_argument("--every", type=float, default=0.0, help="seconds from the start of one task to that of the next, at least")
        p.add_argument("--genesis", required=True, help="the network's genesis.json")
        p.add_argument("--rpc", default="http://127.0.0.1:26657", help="the RPC address of one's own full node, which is trusted")
        p.add_argument("--key", required=True, help="the file with its key")
        _ledger_option(p)
        p.set_defaults(func=func)

    p = sub.add_parser("trial", help="what a trial has shown, from the blocks (ADR 0020 §3.4)").add_subparsers(dest="trial_command", required=True)
    for name, about in (("report", "whether it passed, and what is missing; exits with 1 if anything is"),
                        ("witness", "the last block that this node has, for the report: each who ran a node gives one")):
        q = p.add_parser(name, help=about)
        q.add_argument("--genesis", required=True, help="the network's genesis.json, with its recoveries")
        q.add_argument("--blocks", required=True, help="a stopped node's application.sqlite, or a copy of it")
        q.add_argument("--plan", required=True, help="what was planned and done, as docs/trial says")
        if name == "report":
            q.add_argument("--witness", nargs="*", default=[], help="the files that dgi trial witness wrote")
        else:
            q.add_argument("--operator-id", required=True, help="whose node it is")
        q.set_defaults(func=_cmd_trial)

    p = sub.add_parser("branch", help="go on separately from a network's ledger, by rules of one's own (ADR 0017)")
    p = p.add_subparsers(dest="branch_command", required=True)
    for name, about in (
            ("plan", "make the genesis of a branch, and its ancestor's snapshot, from a file with the group's choices"),
            ("sign", ("sign it as the operator of one of its validators or members, once one's own copy has given the same; the "
                      "signature is put into the file")),
            ("collect", "put the signatures from other copies of it into this one; exits with 1 while one is missing"),
            ("check", ("check it against one's own copy of the ancestor's ledger, and show what the ancestor has done since; "
                       "exits with 1 if anything is wrong or a signature is missing"))):
        q = p.add_parser(name, help=about)
        q.set_defaults(func=_cmd_branch)
        if name != "plan":
            q.add_argument("--branch", required=True, help="the branch's genesis.json")
        if name == "collect":
            q.add_argument("copies", nargs="+", help="signed copies of it")
            continue
        q.add_argument("--genesis", required=True, help="the ancestor's genesis.json")
        q.add_argument("--blocks", required=True, help="one's own copy of the ancestor's ledger: a stopped node's "
                                                       "application.sqlite, or a copy of it")
        if name == "plan":
            q.add_argument("--height", type=int, required=True, help="the block to start from; the next one has to be in the copy")
            q.add_argument("--choices", required=True, help="a JSON file: name, document_hash, validators, governance; and "
                                                            "params, validator_criteria, checker_operators, beacon, lifted, public, "
                                                            "genesis_time")
            q.add_argument("--out", required=True, help="a directory for genesis.json and ancestor.snapshot")
        elif name == "sign":
            q.add_argument("--operator-id", required=True)
            q.add_argument("--key", required=True, help="the file with the operator's key")

    p = sub.add_parser("genesis", help="the first genesis of a network, signed by everybody it names (ADR 0020 §3.3)")
    p = p.add_subparsers(dest="genesis_command", required=True)
    for name, about in (
            ("plan", "make it from a file with the choices, for this release and this Python"),
            ("sign", "see what it says, and sign it as the operator of one of its validators, members or checkers"),
            ("collect", "put the signatures of other copies into this one; exits with 1 while one is missing"),
            ("check", "see what it says, how long its periods are, and what is wrong with it; exits with 1 if anything is")):
        q = p.add_parser(name, help=about)
        q.set_defaults(func=_cmd_genesis)
        if name == "plan":
            q.add_argument("--choices", required=True, help="a JSON file, as docs/join/genesis-choices.example.json")
            q.add_argument("--out", required=True, help="the new genesis.json")
            continue
        q.add_argument("--genesis", required=True, help="its genesis.json")
        if name == "collect":
            q.add_argument("copies", nargs="+", help="signed copies of it")
            continue
        q.add_argument("--block-ms", type=float, help="how long a block takes, as it was measured: periods are shown for that")
        q.add_argument("--text", action="append", default=[], metavar="FILE", help="a text that it should name; as often as there are some")
        if name == "sign":
            q.add_argument("--operator-id", required=True)
            q.add_argument("--key", required=True, help="the file with the operator's key")
            q.add_argument("--yes", action="store_true", help="don't ask before it is signed")
        else:
            q.add_argument("--json", action="store_true", help="print it as JSON")

    p = sub.add_parser("validators", help="the validator set and its shares against the cap, from a CometBFT node "
                                          "(ADR 0007 §34.3 item 9)")
    p.add_argument("--rpc", default="http://127.0.0.1:26657", help="the node's CometBFT RPC address")
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    p.set_defaults(func=_cmd_validators)

    p = sub.add_parser("beacon-relay", help="relay the drand rounds a CometBFT network waits on (ADR 0009 §3 item 5)")
    p.add_argument("--rpc", default="http://127.0.0.1:26657", help="a node's CometBFT RPC address")
    p.add_argument("--every", type=float, default=0, help="keep relaying, every this many seconds")
    p.add_argument("--budget", type=float, default=15.0,
                   help="the most seconds a pass spends fetching rounds (ADR 0009 §11.11 item 2)")
    p.set_defaults(func=_cmd_beacon_relay)

    argv = sys.argv[1:] if argv is None else argv
    _own_parsers(sub, argv[0] if argv else None)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
