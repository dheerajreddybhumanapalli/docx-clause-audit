"""Optional tracing.

Tracing is a convenience, never a dependency: every helper swallows its own
errors, and with tracing disabled all calls are no-ops. Contract text and email
addresses are never recorded — only names, sizes and counts.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager, suppress
from collections.abc import Iterator, Mapping

logger = logging.getLogger(__name__)


class Tracer:
    """Small facade over LangSmith, or a no-op when disabled."""

    def __init__(self, enabled: bool = False, project: str = "", api_key: str = "") -> None:
        self.enabled = bool(enabled and api_key)
        self.project = project
        self.api_key = api_key
        self._client = None
        self._run = None
        if self.enabled:
            try:
                from langsmith import Client

                self._client = Client(api_key=api_key)
            except Exception as exc:  # pragma: no cover - optional dependency
                logger.info("tracing disabled: %s", exc)
                self.enabled = False

    def start(self, name: str, metadata: dict | None = None) -> None:
        if not self.enabled or self._client is None:
            return
        try:
            self._run = self._client.create_run(
                name=name,
                run_type="chain",
                project_name=self.project,
                inputs={},
                extra={"metadata": metadata or {}},
            )
        except Exception as exc:  # pragma: no cover - network
            logger.info("trace start failed: %s", exc)

    @contextmanager
    def span(self, name: str, **metadata) -> Iterator[None]:
        """Record a child step; never raises."""
        if not self.enabled or self._run is None or self._client is None:
            yield
            return
        child = None
        try:
            child = self._client.create_run(
                name=name,
                run_type="tool",
                project_name=self.project,
                parent_run_id=getattr(self._run, "id", None),
                inputs={},
                extra={"metadata": metadata},
            )
        except Exception as exc:  # pragma: no cover - network
            logger.info("trace span failed: %s", exc)
        try:
            yield
        finally:
            if child is not None:
                with suppress(Exception):
                    self._client.update_run(child.id, end_time=None)

    def log_error(self, exc: BaseException) -> None:
        if not self.enabled or self._run is None or self._client is None:
            return
        with suppress(Exception):
            self._client.update_run(
                self._run.id,
                error=type(exc).__name__,
                outputs={"error": str(exc)[:500]},
            )

    def end(self, status: str = "success") -> None:
        if not self.enabled or self._run is None or self._client is None:
            return
        try:
            self._client.update_run(self._run.id, outputs={"status": status})
        except Exception as exc:  # pragma: no cover - network
            logger.info("trace end failed: %s", exc)
        finally:
            self._run = None


def tracer_from_env(env: Mapping[str, str] | None = None) -> Tracer:
    """Build a tracer from ``LANGSMITH_*`` variables; disabled by default."""
    import os

    env = env if env is not None else os.environ
    enabled = (env.get("LANGSMITH_TRACING") or "").strip().lower() in {"1", "true", "yes"}
    return Tracer(
        enabled=enabled,
        project=(env.get("LANGSMITH_PROJECT") or "").strip(),
        api_key=(env.get("LANGSMITH_API_KEY") or "").strip(),
    )
