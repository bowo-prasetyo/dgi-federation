"""dgi check-weights: the served Ollama models against the declared weights_hash."""

from dataclasses import replace
from pathlib import Path

from dgi.cli import main
from dgi.config import load_config
from dgi.weights import check_weights, parse_ollama_list

ROOT = Path(__file__).resolve().parent.parent
POOL6 = ROOT / "configs" / "colab-pool6.example.toml"

# `ollama list` as the Kaggle recording of 2026-12-10 printed it.
LISTING = """NAME                ID              SIZE      MODIFIED
olmo2:7b            4208d3b406db    4.5 GB    Less than a second ago
granite3.3:2b       07bd1f170855    1.5 GB    37 seconds ago
phi4-mini:latest    78fad5d182a7    2.5 GB    45 seconds ago
gemma3:4b           68ceab7e468a    3.4 GB    About a minute ago
llama3.1:8b         46e0c10c039e    4.9 GB    About a minute ago
qwen2.5:7b          845dbda0ea48    4.7 GB    2 minutes ago
"""


def test_parse_skips_the_header_and_reads_untagged_names():
    served = parse_ollama_list(LISTING + "\n")
    assert served["phi4-mini:latest"] == "78fad5d182a7" and "NAME" not in served and len(served) == 6


def test_both_pool_configs_match_the_recorded_listing():
    for name in ("colab-pool.example.toml", "colab-pool6.example.toml"):
        result = check_weights(load_config(ROOT / "configs" / name), LISTING)
        assert result.ok and not result.unchecked, name
        assert len(result.matched) == (6 if "pool6" in name else 5)


def test_other_weights_under_the_same_tag_are_a_mismatch():
    result = check_weights(load_config(POOL6), LISTING.replace("845dbda0ea48", "0123456789ab"))
    assert not result.ok and len(result.problems) == 1
    assert "qwen2.5:7b" in result.problems[0] and "0123456789ab" in result.problems[0]


def test_a_model_not_pulled_is_a_problem():
    listing = "\n".join(line for line in LISTING.splitlines() if not line.startswith("olmo2"))
    result = check_weights(load_config(POOL6), listing)
    assert not result.ok and "node-f" in result.problems[0] and "not in `ollama list`" in result.problems[0]


def test_a_node_without_an_ollama_hash_is_unchecked_not_failed():
    cfg = load_config(POOL6)
    n = cfg.nodes[0]
    n.spec = replace(n.spec, model=replace(n.spec.model, weights_hash=None))
    result = check_weights(cfg, LISTING)
    assert result.ok and len(result.unchecked) == 1 and len(result.matched) == 5


def test_the_cli_exits_non_zero_on_a_mismatch(tmp_path, capsys):
    good, bad = tmp_path / "good.txt", tmp_path / "bad.txt"
    good.write_text(LISTING)
    bad.write_text(LISTING.replace("4208d3b406db", "ffffffffffff"))
    assert main(["check-weights", "--config", str(POOL6), "--listing", str(good)]) == 0
    assert main(["check-weights", "--config", str(POOL6), "--listing", str(bad)]) == 1
    assert "MISMATCH  node-f (olmo2:7b)" in capsys.readouterr().out
