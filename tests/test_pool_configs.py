"""The real-model pool configs: the five-model pool and the six-model pool built on it."""

from pathlib import Path

from dgi.config import load_config
from dgi.eval.gating import pair_independence

ROOT = Path(__file__).resolve().parent.parent
FIVE = load_config(ROOT / "configs" / "colab-pool.example.toml")
SIX = load_config(ROOT / "configs" / "colab-pool6.example.toml")


def test_the_six_model_pool_is_the_five_model_pool_plus_olmo():
    five = {n.spec.node_id: n for n in FIVE.nodes}
    six = {n.spec.node_id: n for n in SIX.nodes}
    assert set(six) == set(five) | {"node-f"}
    for node_id, n in five.items():  # the same five nodes, unchanged, so their settings and prompts match
        assert six[node_id].spec == n.spec and six[node_id].provider == n.provider
    f = six["node-f"]
    assert f.spec.model.model_id == "olmo2:7b" and f.spec.model.family == "olmo"
    assert f.spec.model.lineage_status == "declared" and f.spec.model.known_ancestors == ("OLMo-2-1124-7B",)
    assert f.spec.operator_id not in {n.spec.operator_id for n in FIVE.nodes}
    assert f.spec.role == ""  # not in configuration A's fixed roles
    # Same inference settings as the other nodes: only the model differs.
    assert {k: v for k, v in f.provider.items()} == {k: v for k, v in five["node-a"].provider.items()}
    assert (SIX.selection, SIX.baseline_node, SIX.allow_code_execution) == \
        (FIVE.selection, FIVE.baseline_node, FIVE.allow_code_execution)
    assert SIX.network_id != FIVE.network_id


def _established(cfg):
    return {tuple(sorted(p)) for p, v in pair_independence(cfg).items() if v["established"]}


def test_olmo_adds_four_independent_pairs():
    five, six = _established(FIVE), _established(SIX)
    assert len(five) == 6 and five < six
    assert six - five == {("node-a", "node-f"), ("node-b", "node-f"), ("node-c", "node-f"), ("node-e", "node-f")}
    reasons = pair_independence(SIX)[("node-d", "node-f")]["reasons"]
    assert reasons == ["lineage not fully declared"]  # phi4-mini, as with every other node


def test_the_six_model_pool_records_and_replays(tmp_path):
    """Every node answers and reviews every other node's answer, and the replay sees all six."""
    from dgi.eval.gating import gating_comparison
    from dgi.providers import ModelProvider
    from dgi.replay import record
    from dgi.tasks import load_tasks

    class Fixed(ModelProvider):
        def __init__(self, model_id):
            self.model_id = model_id

        def describe(self):
            return {"prompts": {"template_version": "t", "solve_system": "s", "review_system": "r",
                                "templates": {"solve_prompt": "s", "review_prompt": "r"}},
                    "inference": {"model_id": self.model_id}}

        def solve(self, task, *, sample=0):
            return {"answer": task.reference["answer"], "rationale": "r"}

        def review(self, task, hypothesis):
            return {"verdict": "accept", "concerns": []}

    tasks = load_tasks(ROOT / "benchmarks" / "math-60.jsonl")[:2]
    record(SIX, tasks, tmp_path / "cache", providers={n.spec.node_id: Fixed(n.spec.model.model_id) for n in SIX.nodes})
    g = gating_comparison(SIX, tasks, tmp_path / "cache", resamples=50)
    assert g["all_triples"]["triples"] == len(tasks) * 6 * 5 * 4 and g["missing_reviews"] == 0
    assert g["independent_pairs"]["triples"] == len(tasks) * 2 * 10 * 4
