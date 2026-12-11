"""Check that the models Ollama serves are the ones a config declares (``weights_hash``).

An Ollama tag such as ``qwen2.5:7b`` can be re-published with new weights. A
recording made partly before and partly after that would mix two models under
one name. A config can pin each model to the ID ``ollama list`` shows, written
``weights_hash = "ollama:<id>"``; this module compares the two before a
recording starts.

Only hashes written ``ollama:<id>`` are checked. A node without one, or with a
hash of another kind, is listed as unchecked, never as a failure.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import FederationConfig

PREFIX = "ollama:"


@dataclass
class WeightsCheck:
    matched: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    unchecked: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def parse_ollama_list(text: str) -> dict[str, str]:
    """``ollama list`` output → {model name: ID}. The header line and blank lines are skipped."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2 or parts[0] == "NAME":
            continue
        out[parts[0]] = parts[1].lower()
    return out


def _served_id(model_id: str, served: dict[str, str]) -> str | None:
    if model_id in served:
        return served[model_id]
    if ":" not in model_id:  # Ollama lists an untagged pull as name:latest
        return served.get(f"{model_id}:latest")
    return None


def check_weights(cfg: FederationConfig, ollama_list: str) -> WeightsCheck:
    served = parse_ollama_list(ollama_list)
    result = WeightsCheck()
    for n in cfg.nodes:
        model = n.spec.model
        label = f"{n.spec.node_id} ({model.model_id})"
        declared = model.weights_hash
        if not declared or not declared.startswith(PREFIX):
            result.unchecked.append(f"{label}: no weights_hash written as {PREFIX}<id>")
            continue
        want = declared[len(PREFIX):].strip().lower()
        got = _served_id(model.model_id, served)
        if got is None:
            result.problems.append(f"{label}: not in `ollama list`; pull it first")
        elif got != want:
            result.problems.append(f"{label}: Ollama serves {got}, the config declares {want}. The tag now points to "
                                   "other weights; answers recorded with it would not be the declared model's")
        else:
            result.matched.append(f"{label}: {got}")
    return result
