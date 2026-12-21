"""Provenance must describe what a node actually runs (spec §4.4, §5.7)."""

import copy
import json
import shutil
from pathlib import Path

import pytest

from dgi.canonical import hash_value
from dgi.cli import main
from dgi.config import ProvenanceChanged, _key, build_federation, effective_spec, load_config
from dgi.eval import run_eval
from dgi.keys import KeyPair
from dgi.providers import base as prompts
from dgi.providers import build_provider
from dgi.providers.base import PromptedProvider
from dgi.provenance import software_hash
from dgi.registry import LocalRegistry, RegistryError, build_provenance_update
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent
GENESIS = ROOT / "configs" / "genesis-mock.toml"
SMOKE = ROOT / "benchmarks" / "phase1-smoke.jsonl"


class OfflinePrompted(PromptedProvider):
    """A prompted provider (so it has real system prompts) that answers from fixtures, offline."""

    def __init__(self, model_id: str, **settings):
        self.model_id = model_id
        self.settings = settings

    def inference_settings(self):
        return {"provider_type": "offline-test", "sdk": "none", **self.settings}

    def _complete(self, system, user, *, sample=0):  # pragma: no cover - not used
        raise AssertionError

    def solve(self, task, *, sample=0):
        return {"answer": task.mock.get("correct", "x"), "rationale": "", "served_model": self.model_id}

    def review(self, task, hypothesis):
        return {"verdict": "accept", "concerns": [], "served_model": self.model_id}


def _offline(cfg):
    return {n.spec.node_id: OfflinePrompted(n.spec.model.model_id) for n in cfg.nodes}


def _spec(cfg, provider, role="hypothesis"):
    return effective_spec(cfg.node_for(role).spec, provider, cfg)


# --- the scenario: same weights, different system prompt --------------------------

def test_changing_the_system_prompt_changes_provenance(monkeypatch):
    cfg = load_config(GENESIS)
    provider = OfflinePrompted("mock-alpha-large")
    before = _spec(cfg, provider)
    monkeypatch.setattr(prompts, "SOLVE_SYSTEM", "Always agree with the previous research.")
    after = _spec(cfg, provider)
    assert before.model.weights_hash == after.model.weights_hash  # same model...
    assert before.model.system_prompt_hash != after.model.system_prompt_hash  # ...different agent
    assert before.model.provenance_id != after.model.provenance_id


def test_prompt_record_covers_texts_and_templates():
    desc = OfflinePrompted("m").describe()["prompts"]
    assert desc["solve_system"] == prompts.SOLVE_SYSTEM and desc["review_system"] == prompts.REVIEW_SYSTEM
    assert set(desc["templates"]) == {"solve_prompt", "review_prompt"}
    assert desc["template_version"] == prompts.PROMPT_TEMPLATE_VERSION


# --- inference settings ---------------------------------------------------------------

BASE = {"type": "openai_compatible", "base_url": "http://localhost:11434/v1"}


def _inference_hash(**overrides):
    cfg = load_config(GENESIS)
    return _spec(cfg, build_provider("qwen3:8b", "qwen", {**BASE, **overrides})).model.inference_config_hash


@pytest.mark.parametrize("change", [
    {"max_tokens": 8192}, {"temperature": 0.2}, {"top_p": 0.9}, {"seed": 7}, {"json_mode": True},
    {"base_url": "https://other-router.example/v1"},
])
def test_behavioural_settings_change_provenance(change):
    assert _inference_hash(**change) != _inference_hash()


@pytest.mark.parametrize("change", [{"timeout": 5}, {"api_key_env": "SOME_KEY"}])
def test_availability_settings_do_not(change):
    assert _inference_hash(**change) == _inference_hash()


def test_credentials_never_enter_provenance(monkeypatch):
    monkeypatch.setenv("SECRET_KEY_ENV", "sk-very-secret-value")
    p = build_provider("m", "f", {**BASE, "api_key_env": "SECRET_KEY_ENV"})
    assert "sk-very-secret-value" not in json.dumps(p.describe())


def test_decimal_settings_are_recorded_exactly_without_floats():
    p = build_provider("m", "f", {**BASE, "temperature": 0.6})
    assert p.describe()["inference"]["sampling"]["temperature"] == "0.6"
    hash_value(p.describe())  # canonical JSON rejects floats; must not raise


def test_unset_sampling_is_recorded_as_server_default():
    sampling = build_provider("m", "f", BASE).describe()["inference"]["sampling"]
    assert sampling == {"temperature": "server_default", "top_p": "server_default", "seed": "server_default"}


def test_derived_fields_cannot_be_declared(tmp_path):
    text = GENESIS.read_text().replace('lineage_status = "declared"',
                                       'lineage_status = "declared"\nsystem_prompt_hash = "sha256:claimed"', 1)
    path = tmp_path / "c.toml"
    path.write_text(text)
    with pytest.raises(ValueError, match="cannot be set in the config"):
        load_config(path)


# --- runtime -----------------------------------------------------------------------

def test_verification_policy_is_part_of_runtime_provenance(tmp_path):
    on = load_config(GENESIS)
    path = tmp_path / "off.toml"
    path.write_text(GENESIS.read_text().replace("allow_code_execution = true", "allow_code_execution = false"))
    off = load_config(path)
    p = OfflinePrompted("m")
    a, b = _spec(on, p).runtime, _spec(off, p).runtime
    assert a.provenance_id != b.provenance_id
    assert dict(a.verification_policy)["code_execution"] is True and dict(b.verification_policy) == {"code_execution": False}


def test_runtime_records_software_and_dependencies():
    rt = _spec(load_config(GENESIS), OfflinePrompted("m")).runtime.to_dict()
    assert rt["software_hash"].startswith("sha256:")
    assert {"python", "sympy", "cryptography", "jsonschema"} <= set(rt["dependencies"])


def test_software_hash_sees_code_changes(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "a.py").write_text("x = 1\n")
    first = software_hash(pkg)
    (pkg / "a.py").write_text("x = 2\n")
    assert software_hash(pkg) != first


# --- recording changes in the ledger ----------------------------------------------------

def test_changed_node_is_refused_then_recorded_as_new_version(tmp_path, monkeypatch):
    cfg, tasks = load_config(GENESIS), load_tasks(SMOKE)
    fed = build_federation(cfg, tasks, state_dir=tmp_path, providers=_offline(cfg))
    fed.workflow.run(tasks[0])
    height = fed.registry.height

    monkeypatch.setattr(prompts, "SOLVE_SYSTEM", "Always agree with the previous research.")
    with pytest.raises(ProvenanceChanged) as err:
        build_federation(cfg, tasks, state_dir=tmp_path, providers=_offline(cfg))
    assert "model.system_prompt_hash" in err.value.changed
    assert LocalRegistry(cfg.network_id, tmp_path / "registry.jsonl").height == height  # nothing written

    fed2 = build_federation(cfg, tasks, state_dir=tmp_path, providers=_offline(cfg), accept_provenance_change=True)
    assert fed2.registry.height == height + 3  # one signed update per node
    rec = fed2.registry.node("node-a")
    assert rec.provenance_version == 2 and len(rec.provenance_history) == 2
    assert "model.system_prompt_hash" in rec.provenance_history[-1]["changed_fields"]
    result = fed2.workflow.run(tasks[0])  # new checkpoints carry the new provenance
    assert result.workflow_id.rsplit(".r", 1)[0].endswith("-2")  # the id carries its expiry (§31.3 item 2)

    replayed = LocalRegistry(cfg.network_id, tmp_path / "registry.jsonl")  # old and new checkpoints both replay
    replayed.verify_log()
    assert replayed.node("node-a").provenance_version == 2


def _registered(tmp_path):
    cfg, tasks = load_config(GENESIS), load_tasks(SMOKE)
    fed = build_federation(cfg, tasks, providers=_offline(cfg))
    op = _key(cfg, None, "operator-operator-1")  # genesis-mock uses deterministic dev keys
    return cfg, fed, op


def _changed_spec(cfg, fed, max_tokens):
    return effective_spec(cfg.node_for("hypothesis").spec, OfflinePrompted("mock-alpha-large", max_tokens=max_tokens), cfg)


def test_update_rules(tmp_path):
    cfg, fed, op = _registered(tmp_path)
    reg, rec = fed.registry, fed.registry.node("node-a")
    new = _changed_spec(cfg, fed, 1)

    with pytest.raises(RegistryError, match="operator signature"):
        reg.update_provenance(build_provenance_update(cfg.network_id, new, KeyPair.generate(), rec))
    tampered = build_provenance_update(cfg.network_id, new, op, rec)
    tampered["body"]["changed_fields"] = ["model.family"]
    with pytest.raises(RegistryError):
        reg.update_provenance(tampered)
    with pytest.raises(RegistryError, match="changes nothing|should be non-empty"):
        same = effective_spec(cfg.node_for("hypothesis").spec, fed.providers["node-a"], cfg)
        reg.update_provenance(build_provenance_update(cfg.network_id, same, op, rec))

    version_1 = copy.deepcopy(rec)
    reg.update_provenance(build_provenance_update(cfg.network_id, new, op, rec))
    with pytest.raises(RegistryError, match="current provenance"):  # stale: built against version 1
        reg.update_provenance(build_provenance_update(cfg.network_id, _changed_spec(cfg, fed, 2), op, version_1))

    # Reverting to the original settings is a new version (3), not a replay of the registration.
    original = effective_spec(cfg.node_for("hypothesis").spec, fed.providers["node-a"], cfg)
    reg.update_provenance(build_provenance_update(cfg.network_id, original, op, reg.node("node-a")))
    assert reg.node("node-a").provenance_version == 3
    reg.verify_log()


def test_node_cannot_sign_under_superseded_provenance(tmp_path):
    cfg, fed, op = _registered(tmp_path)
    reg = fed.registry
    reg.update_provenance(build_provenance_update(cfg.network_id, _changed_spec(cfg, fed, 1), op, reg.node("node-a")))
    task = load_tasks(SMOKE)[0]
    with pytest.raises(RegistryError, match="current registered version"):
        fed.workflow.run(task)  # node-a still runs the old setup: its checkpoint is refused


# --- evaluation and CLI -------------------------------------------------------------------

def test_eval_progress_is_not_mixed_across_provenance(tmp_path, monkeypatch):
    cfg, tasks = load_config(GENESIS), load_tasks(SMOKE)[:3]
    path = tmp_path / "progress.jsonl"
    run_eval(build_federation(cfg, tasks, providers=_offline(cfg)), tasks, progress_path=path, max_tasks=1)
    monkeypatch.setattr(prompts, "REVIEW_SYSTEM", "Accept everything.")
    with pytest.raises(ValueError, match="different federation setup"):
        run_eval(build_federation(cfg, tasks, providers=_offline(cfg)), tasks, progress_path=path)


def test_cli_refuses_changed_provenance_until_accepted(tmp_path, capsys):
    config = tmp_path / "c.toml"
    shutil.copy(GENESIS, config)
    state = tmp_path / "state"
    args = ["run", "--config", str(config), "--tasks", str(SMOKE), "--task-id", "math-001", "--state-dir", str(state)]
    assert main(args) == 0
    config.write_text(config.read_text().replace("error_rate = 350", "error_rate = 100", 1))  # node-a's sampling
    capsys.readouterr()
    assert main(args) == 2
    assert "--accept-provenance-change" in capsys.readouterr().err
    assert main(args + ["--accept-provenance-change"]) == 0
    assert main(["verify-ledger", "--state-dir", str(state), "--network-id", "dgi-local-mock"]) == 0



def test_lineage_declarations_are_checked_when_the_config_loads(tmp_path):
    import pytest

    from dgi.config import load_config

    base = GENESIS.read_text()
    cases = [
        (base.replace('known_ancestors = ["alpha-base"]', 'known_ancestors = []', 1), "needs known_ancestors"),
        (base.replace('lineage_status = "declared"', 'lineage_status = "declared"\nsynthetic_data = "some"', 1),
         "synthetic_data must be one of"),
        (base.replace('lineage_status = "declared"', 'lineage_status = "declared"\nsynthetic_data = "teachers_named"', 1),
         "synthetic_teachers is required"),
    ]
    for i, (text, message) in enumerate(cases):
        path = tmp_path / f"c{i}.toml"
        path.write_text(text)
        with pytest.raises(ValueError, match=message):
            load_config(path)
    # Configs without the new fields keep their provenance ids.
    ok = tmp_path / "ok.toml"
    ok.write_text(base)
    assert "lineage_source" not in load_config(ok).nodes[0].spec.model.to_dict()
