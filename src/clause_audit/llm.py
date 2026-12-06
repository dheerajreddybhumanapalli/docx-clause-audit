"""Model access for the review stage.

The production job called an LLM endpoint from a Databricks notebook. The demo
keeps that interface but makes it swappable:

* :class:`OpenAICompatibleClient` — any chat-completions endpoint that supports
  a JSON schema response format (Azure OpenAI, vLLM, OpenRouter, ...). Key and
  base URL come from the environment; no key is ever read from a file in the
  repo.
* :class:`CachedClient` — content-addressed cache, so re-running the audit costs
  nothing and produces byte-identical findings.

CI never calls the network: the review stage defaults to the deterministic
offline judge and only uses this module when a backend is explicitly selected.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Protocol


class LLMError(RuntimeError):
    """The model backend is unavailable or returned something unusable."""


class ChatClient(Protocol):
    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        """Return a JSON object conforming to ``schema``."""


class OpenAICompatibleClient:
    """Minimal client for an OpenAI-compatible ``/chat/completions`` endpoint."""

    def __init__(
        self,
        model: str,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.model = model
        self.base_url = (
            base_url or os.environ.get("LLM_BASE_URL") or "https://api.openai.com/v1"
        ).rstrip("/")
        self.api_key = api_key or os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
        self.timeout = timeout
        if not self.api_key:
            raise LLMError(
                "LLM_API_KEY / OPENAI_API_KEY が未設定。offline バックエンドを使うこと。"
            )

    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "verdict", "strict": True, "schema": schema},
            },
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:  # pragma: no cover - network path
            raise LLMError(f"LLM HTTP {exc.code}: {exc.read()[:400]!r}") from exc
        except (
            urllib.error.URLError,
            TimeoutError,
        ) as exc:  # pragma: no cover - network path
            raise LLMError(f"LLM に接続できない: {exc}") from exc

        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:  # pragma: no cover - network path
            raise LLMError(f"応答の形式が不正: {body!r}") from exc
        return json.loads(content)


class CachedClient:
    """Wrap a client with a content-addressed on-disk cache."""

    def __init__(self, inner: ChatClient, cache_dir: str | Path = ".cache/review") -> None:
        self.inner = inner
        self.cache_dir = Path(cache_dir)

    def _path(self, system: str, user: str, schema: dict[str, Any]) -> Path:
        digest = hashlib.sha256(
            json.dumps([system, user, schema], ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        return self.cache_dir / f"{digest}.json"

    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        path = self._path(system, user, schema)
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        result = self.inner.complete_json(system, user, schema)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return result


def client_from_env(model: str | None = None) -> ChatClient:
    """Build the production client from environment configuration."""
    return CachedClient(
        OpenAICompatibleClient(model=model or os.environ.get("LLM_MODEL", "gpt-4o-mini"))
    )
