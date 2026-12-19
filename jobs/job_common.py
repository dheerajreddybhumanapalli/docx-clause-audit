"""Shared helpers for Databricks notebook job wrappers.

Every secret is read from the secret store (one configured scope); nothing is
hard-coded. Notebook wrappers stay thin and call the importable job modules.
"""

from __future__ import annotations

from collections.abc import Mapping

from core.email_notify import greeting_name
from core.jobs import decode_job_param

DEFAULT_SECRET_SCOPE = "app-secrets"

SECRET_KEYS = (
    "tenant-id",
    "client-id",
    "client-secret",
    "llm-endpoint",
    "llm-api-key",
    "llm-api-version",
    "llm-deployment",
    "generation-deployment",
    "di-endpoint",
    "di-key",
    "sharepoint-hostname",
    "site-name",
    "site-relative-path",
    "project-root",
    "company-name",
    "template-folder-name",
    "tpa-folder-name",
    "playbook-folder-name",
    "commented-folder-name",
    "finalized-playbook-folder",
    "feedback-folder",
    "feedback-form-url",
    "ses-sender",
    "ses-reply-to",
    "ses-region",
    "databricks-instance",
    "databricks-token",
    "langsmith-api-key",
)

# key -> secret scope. One place to change if scopes differ per environment.
SCOPES: dict[str, str] = {key: DEFAULT_SECRET_SCOPE for key in SECRET_KEYS}


def decode_params(params: Mapping[str, object] | None) -> dict[str, str]:
    """Decode every widget value as soon as it is read from the notebook."""
    return {key: decode_job_param(value) for key, value in (params or {}).items()}


def first_name(email: str) -> str:
    return greeting_name(email) or "user"


def current_run_id(dbutils) -> str:
    """Read the current Databricks run id, or ``"interactive"`` on failure."""
    try:
        context = dbutils.notebook.entry_point.getDbutils().notebook().getContext()
        value = context.currentRunId().get()
        return str(value) if value is not None else "interactive"
    except Exception:
        return "interactive"


def run_id_from_context(context=None) -> str:
    """Return the run id as a string, or ``"interactive"`` when unavailable."""
    if context is None:
        return "interactive"
    value = getattr(context, "run_id", None)
    if callable(value):
        try:
            value = value()
        except Exception:  # pragma: no cover - runtime context
            return "interactive"
    if value is None:
        return "interactive"
    return str(value)


def load_secrets(
    dbutils, keys: tuple[str, ...], default_scope: str = DEFAULT_SECRET_SCOPE
) -> dict[str, str]:
    """Read the configured keys from the secret store through ``dbutils``."""
    values: dict[str, str] = {}
    for key in keys:
        scope = SCOPES.get(key, default_scope)
        values[key] = dbutils.secrets.get(scope=scope, key=key)
    return values
