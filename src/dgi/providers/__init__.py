"""Model providers. Each node chooses its own; none is required by the federation."""

from __future__ import annotations

from typing import Any

from .base import ModelProvider, ProviderError, ProviderRefusal
from .mock import MockProvider

__all__ = ["ModelProvider", "ProviderError", "ProviderRefusal", "MockProvider", "build_provider"]


def build_provider(model_id: str, family: str, cfg: dict[str, Any]) -> ModelProvider:
    ptype = cfg.get("type")
    if ptype == "mock":
        return MockProvider(
            model_id, family,
            error_rate=int(cfg.get("error_rate", 300)),
            correlation=int(cfg.get("correlation", 700)),
            review_skill=int(cfg.get("review_skill", 600)),
            seed=str(cfg.get("seed", "0")),
        )
    if ptype == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(model_id, effort=cfg.get("effort", "medium"),
                                 fallbacks=bool(cfg.get("fallbacks", True)))
    if ptype == "openai_compatible":
        from .openai_compat import OpenAICompatibleProvider

        return OpenAICompatibleProvider(
            model_id, base_url=cfg["base_url"], api_key_env=cfg.get("api_key_env"),
            max_tokens=int(cfg.get("max_tokens", 4096)), timeout=int(cfg.get("timeout", 600)),
            json_mode=bool(cfg.get("json_mode", False)),
            temperature=_decimal(cfg.get("temperature")), top_p=_decimal(cfg.get("top_p")),
            seed=int(cfg["seed"]) if "seed" in cfg else None,
            sample_temperature=_decimal(cfg.get("sample_temperature")),
        )
    raise ValueError(f"unknown provider type {ptype!r}")


def _decimal(value: Any) -> str | None:
    """TOML gives floats; provenance needs exact text. 0.6 -> "0.6"."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"expected a number, got {value!r}")
    return repr(value) if isinstance(value, float) else str(value)
