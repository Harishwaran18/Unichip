"""Pluggable LLM provider layer with a deterministic offline fallback.

Providers are deliberately dependency-free: HTTP calls use the standard library
so that `pip install unichip` never drags in a vendor SDK. When no API key is
configured the pipeline still runs end-to-end through the offline template
provider, which is what makes the benchmark suite reproducible.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from abc import ABC, abstractmethod


class ProviderError(RuntimeError):
    """Raised when an LLM provider cannot be reached or returns an invalid payload."""


class LLMProvider(ABC):
    """Minimal text-completion interface used by the generators and repair engine."""

    name: str = "abstract"

    @abstractmethod
    def complete(self, system: str, prompt: str, max_tokens: int = 4096) -> str:
        """Return the model completion for a system/user prompt pair."""

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return f"<{type(self).__name__} name={self.name!r}>"


class OfflineTemplateProvider(LLMProvider):
    """Deterministic provider used when no API key is present.

    It never fabricates RTL: callers detect this provider and fall back to the
    template generators, so an offline run produces exactly the same verified
    artifacts as a keyed run that never needed the LLM.
    """

    name = "offline-template"

    def complete(self, system: str, prompt: str, max_tokens: int = 4096) -> str:
        return ""


def _post_json(url: str, headers: dict[str, str], payload: dict, timeout_s: int) -> dict:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # pragma: no cover - network path
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise ProviderError(f"{url} returned HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:  # pragma: no cover
        raise ProviderError(f"Request to {url} failed: {exc}") from exc


class OpenAIProvider(LLMProvider):
    """Chat Completions provider (works with any OpenAI-compatible endpoint)."""

    name = "openai"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout_s: int = 120,
    ) -> None:
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        if not self.api_key:
            raise ProviderError("OPENAI_API_KEY is not set.")
        self.model = model or os.environ.get("UNICHIP_MODEL", "gpt-4o-mini")
        self.base_url = (
            base_url or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        ).rstrip("/")
        self.timeout_s = timeout_s

    def complete(self, system: str, prompt: str, max_tokens: int = 4096) -> str:
        data = _post_json(
            f"{self.base_url}/chat/completions",
            {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            {
                "model": self.model,
                "max_tokens": max_tokens,
                "temperature": 0.0,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            },
            self.timeout_s,
        )
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:  # pragma: no cover
            raise ProviderError(f"Unexpected OpenAI response shape: {data}") from exc


class AnthropicProvider(LLMProvider):
    """Anthropic Messages API provider."""

    name = "anthropic"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout_s: int = 120,
    ) -> None:
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not self.api_key:
            raise ProviderError("ANTHROPIC_API_KEY is not set.")
        self.model = model or os.environ.get("UNICHIP_MODEL", "claude-sonnet-4-5")
        self.base_url = (
            base_url or os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
        ).rstrip("/")
        self.timeout_s = timeout_s

    def complete(self, system: str, prompt: str, max_tokens: int = 4096) -> str:
        data = _post_json(
            f"{self.base_url}/v1/messages",
            {
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            },
            {
                "model": self.model,
                "max_tokens": max_tokens,
                "temperature": 0.0,
                "system": system,
                "messages": [{"role": "user", "content": prompt}],
            },
            self.timeout_s,
        )
        try:
            blocks = data["content"]
            return "".join(block.get("text", "") for block in blocks if block.get("type") == "text")
        except (KeyError, TypeError) as exc:  # pragma: no cover
            raise ProviderError(f"Unexpected Anthropic response shape: {data}") from exc


_PROVIDERS = {
    "offline": OfflineTemplateProvider,
    "template": OfflineTemplateProvider,
    "none": OfflineTemplateProvider,
    "openai": OpenAIProvider,
    "anthropic": AnthropicProvider,
}


def select_provider(name: str = "auto") -> LLMProvider:
    """Resolve a provider by name, auto-detecting available API keys."""
    key = (name or "auto").strip().lower()
    if key == "auto":
        if os.environ.get("ANTHROPIC_API_KEY"):
            key = "anthropic"
        elif os.environ.get("OPENAI_API_KEY"):
            key = "openai"
        else:
            key = "offline"
    if key not in _PROVIDERS:
        raise ProviderError(
            f"Unknown provider '{name}'. Choose from: {', '.join(sorted(_PROVIDERS))}."
        )
    return _PROVIDERS[key]()
