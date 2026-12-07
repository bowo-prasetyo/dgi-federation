"""Any server that speaks the common ``/chat/completions`` JSON protocol.

This covers locally hosted open-weight models (llama.cpp server, vLLM, Ollama,
LM Studio, ...), which matters for DGI: a node should be able to take part
without depending on a commercial provider (spec §4.1). Uses only the standard
library. The API key, if any, is read from the environment variable named in
the node config, never from the config file itself.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from .base import PromptedProvider, ProviderError


class OpenAICompatibleProvider(PromptedProvider):
    def __init__(self, model_id: str, *, base_url: str, api_key_env: str | None = None,
                 max_tokens: int = 4096, timeout: int = 600, json_mode: bool = False,
                 temperature: str | None = None, top_p: str | None = None, seed: int | None = None,
                 sample_temperature: str | None = None) -> None:
        """``max_tokens`` must leave room for any thinking a reasoning model does.

        ``json_mode`` asks the server to constrain the reply to a JSON object
        (``response_format``). Many local servers support it; it can conflict
        with a model's thinking output, so it is off by default.

        ``temperature``, ``top_p`` and ``seed`` are sent only when set;
        otherwise the server's defaults apply, which can change when the
        server or model is updated, so set them for comparable runs.
        Decimal values are given as strings (e.g. "0.6") so provenance can
        record them exactly.

        Extra samples of the same prompt (``sample`` > 0, used by the
        self-consistency and best-of-n baselines) use ``sample_temperature``
        and seed ``seed + sample``. Without them, a model pinned to
        temperature 0 and one seed returns the same answer every time, and
        those baselines silently become the single-model baseline.
        """
        for name, value in (("temperature", temperature), ("top_p", top_p),
                            ("sample_temperature", sample_temperature)):
            if value is not None:
                float(value)  # must parse as a number
        self.model_id = model_id
        self.base_url = base_url.rstrip("/")
        self.api_key_env = api_key_env
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.json_mode = json_mode
        self.temperature = None if temperature is None else str(temperature)
        self.top_p = None if top_p is None else str(top_p)
        self.seed = seed
        self.sample_temperature = None if sample_temperature is None else str(sample_temperature)

    def inference_settings(self) -> dict[str, Any]:
        unset = "server_default"
        return {
            "provider_type": "openai_compatible",
            "endpoint": self.base_url,
            "max_tokens": self.max_tokens,
            "json_mode": self.json_mode,
            "sampling": {"temperature": self.temperature or unset, "top_p": self.top_p or unset,
                         "seed": self.seed if self.seed is not None else unset},
            "extra_samples": {"temperature": self.sample_temperature or self.temperature or unset,
                              "seed": "seed + sample" if self.seed is not None else unset},
            "sdk": "urllib (stdlib)",
        }

    def _complete(self, system: str, user: str, *, sample: int = 0) -> tuple[str, str]:
        payload: dict[str, Any] = {
            "model": self.model_id,
            "max_tokens": self.max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if self.json_mode:
            payload["response_format"] = {"type": "json_object"}
        temperature = self.sample_temperature if sample and self.sample_temperature is not None else self.temperature
        if temperature is not None:
            payload["temperature"] = float(temperature)
        if self.top_p is not None:
            payload["top_p"] = float(self.top_p)
        if self.seed is not None:
            payload["seed"] = self.seed + sample
        headers = {"Content-Type": "application/json"}
        if self.api_key_env:
            key = os.environ.get(self.api_key_env)
            if not key:
                raise ProviderError(f"environment variable {self.api_key_env} is not set")
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(f"{self.base_url}/chat/completions", data=json.dumps(payload).encode(),
                                     headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise ProviderError(f"HTTP {e.code} from {self.base_url}: {e.read()[:300]!r}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            raise ProviderError(f"cannot reach {self.base_url}: {e}") from e
        try:
            choice = body["choices"][0]
            text = choice["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as e:
            raise ProviderError(f"unexpected response shape: {str(body)[:300]}") from e
        if choice.get("finish_reason") == "length":
            raise ProviderError("reply truncated at max_tokens", raw=text)
        return text, body.get("model") or self.model_id
