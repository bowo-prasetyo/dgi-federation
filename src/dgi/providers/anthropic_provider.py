"""Claude models via the official Anthropic Python SDK (``pip install 'dgi-federation[anthropic]'``).

Credentials are resolved by the SDK (``ANTHROPIC_API_KEY`` or an
``ant auth login`` profile); nothing is read from DGI config files.

Server-side refusal fallbacks are enabled by default. If a request is declined
and re-run on a fallback model, ``served_model`` reports that, and the workflow
records the provenance mismatch instead of silently attributing the answer to
the registered model.
"""

from __future__ import annotations

from typing import Any

from .base import PromptedProvider, ProviderError, ProviderRefusal

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider(PromptedProvider):
    def __init__(self, model_id: str = DEFAULT_MODEL, *, effort: str = "medium", max_tokens: int = 16000,
                 fallbacks: bool = True, client: Any = None) -> None:
        if client is None:
            try:
                import anthropic
            except ImportError as e:  # pragma: no cover - depends on optional extra
                raise ProviderError("install the 'anthropic' extra: pip install 'dgi-federation[anthropic]'") from e
            client = anthropic.Anthropic()
        self.client = client
        self.model_id = model_id
        self.effort = effort
        self.max_tokens = max_tokens
        self.fallbacks = fallbacks

    def inference_settings(self) -> dict[str, Any]:
        endpoint = getattr(self.client, "base_url", None)
        try:
            from importlib.metadata import version

            sdk = f"anthropic {version('anthropic')}"
        except Exception:
            sdk = "anthropic (version unknown)"
        return {
            "provider_type": "anthropic",
            # The SDK's base URL (an httpx.URL); a test double without one counts as the default.
            "endpoint": str(endpoint) if type(endpoint).__name__ in ("str", "URL") else "sdk_default",
            "max_tokens": self.max_tokens,
            "effort": self.effort,
            "fallbacks": self.fallbacks,  # a fallback can serve a different model
            "sampling": "provider_default",
            "sdk": sdk,
        }

    def _complete(self, system: str, user: str, *, sample: int = 0) -> tuple[str, str]:
        kwargs: dict[str, Any] = {
            "model": self.model_id,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"effort": self.effort},
        }
        if self.fallbacks:
            response = self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
        else:
            response = self.client.messages.create(**kwargs)

        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            raise ProviderRefusal(f"{self.model_id} declined the request (category={category})")
        if response.stop_reason == "max_tokens":
            raise ProviderError("reply truncated at max_tokens")

        text = "".join(block.text for block in response.content if getattr(block, "type", None) == "text")
        served = getattr(response, "model", None) or self.model_id
        iterations = getattr(getattr(response, "usage", None), "iterations", None) or []
        if any(getattr(it, "type", None) == "fallback_message" for it in iterations):
            served = f"{served} (fallback from {self.model_id})"
        return text, served
