"""Orchestration used by the Databricks notebook wrappers.

All Graph, email and model wiring lives here so the notebooks stay thin.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from datetime import datetime

from core import email_notify
from core.email_notify import build_document_link
from core.graph import GraphClient, user_folder
from jobs import checksheet_generation, notify_periodic, tpa_comparison

logger = logging.getLogger(__name__)


class JobSettingsError(RuntimeError):
    """A required secret or setting is missing."""


def _require(secrets: Mapping[str, str], key: str) -> str:
    value = (secrets.get(key) or "").strip()
    if not value:
        raise JobSettingsError(f"missing secret: {key}")
    return value


def build_graph(secrets: Mapping[str, str]) -> GraphClient:
    project_root = secrets.get("project-root") or "Shared Documents"
    return GraphClient(
        tenant_id=_require(secrets, "tenant-id"),
        client_id=_require(secrets, "client-id"),
        client_secret=_require(secrets, "client-secret"),
        hostname=_require(secrets, "sharepoint-hostname"),
        site_name=_require(secrets, "site-name"),
        site_relative_path=secrets.get("site-relative-path") or "",
        project_root=project_root,
    )


def build_llm(secrets: Mapping[str, str], deployment_key: str = "llm-deployment"):
    """Return an ``llm(system, user, max_tokens)`` callable over Azure OpenAI."""
    try:
        import httpx
        from openai import AzureOpenAI
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise JobSettingsError(f"the Azure OpenAI client is not installed: {exc}") from exc

    client = AzureOpenAI(
        azure_endpoint=_require(secrets, "llm-endpoint"),
        api_key=_require(secrets, "llm-api-key"),
        api_version=secrets.get("llm-api-version") or "2024-08-01-preview",
        max_retries=5,
        timeout=httpx.Timeout(3600, connect=60),
    )
    deployment = _require(secrets, deployment_key)

    def llm(system: str, user: str, max_tokens: int) -> dict:
        response = client.chat.completions.create(
            model=deployment,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_completion_tokens=max_tokens,
        )
        choice = response.choices[0]
        usage = getattr(response, "usage", None)
        return {
            "text": choice.message.content or "",
            "finish_reason": choice.finish_reason or "stop",
            "usage": {
                "prompt_tokens": getattr(usage, "prompt_tokens", 0),
                "completion_tokens": getattr(usage, "completion_tokens", 0),
            },
        }

    return llm


def send_configured_email(secrets: Mapping[str, str], to: str, subject: str, body: str) -> None:
    email_notify.send_email(
        subject=subject,
        body=body,
        to=to,
        sender=_require(secrets, "ses-sender"),
        region=_require(secrets, "ses-region"),
        reply_to=secrets.get("ses-reply-to") or "",
    )


def _start_notifications(secrets: Mapping[str, str], email: str, job_name: str, run_id: str) -> str:
    greeting = email_notify.greeting_name(email)
    subject, body = email_notify.start_email(job_name, greeting)
    send_configured_email(secrets, email, subject, body)
    notify_periodic.start_periodic_thread(
        run_id=run_id,
        instance=secrets.get("databricks-instance") or "",
        token=secrets.get("databricks-token") or "",
        email=email,
        job_name=job_name,
        sender=_require(secrets, "ses-sender"),
        region=_require(secrets, "ses-region"),
        reply_to=secrets.get("ses-reply-to") or "",
    )
    return greeting


def _complete(
    *,
    secrets: Mapping[str, str],
    email: str,
    job_name: str,
    greeting: str,
    link: str,
    elapsed: float,
) -> None:
    """Completion email failures must never fail the job."""
    try:
        subject, body = email_notify.completion_email(
            job_name,
            greeting,
            link,
            elapsed,
            feedback_url=secrets.get("feedback-form-url") or "",
        )
        send_configured_email(secrets, email, subject, body)
    except Exception as exc:
        logger.error("completion email failed: %s", exc)


def run_checksheet_job(
    *,
    secrets: Mapping[str, str],
    template_name: str,
    email: str,
    username: str,
    run_id: str = "interactive",
    start: float | None = None,
    now: datetime | None = None,
) -> dict:
    started = start if start is not None else time.monotonic()
    graph = build_graph(secrets)
    job_name = "Playbook generation"
    greeting = _start_notifications(secrets, email, job_name, run_id)

    template_folder = user_folder(username, _require(secrets, "template-folder-name"))
    template_bytes = graph.download(f"{template_folder}/{template_name}")
    llm = build_llm(secrets, "generation-deployment")
    docx_bytes, stats = checksheet_generation.generate_checksheet(
        template_bytes,
        template_name,
        company_name=_require(secrets, "company-name"),
        call_llm=llm,
        di_endpoint=secrets.get("di-endpoint") or "",
        di_key=secrets.get("di-key") or "",
    )
    filename = checksheet_generation.output_filename(
        template_name, email_notify.greeting_name(email), when=now
    )
    playbook_folder = user_folder(username, _require(secrets, "playbook-folder-name"))
    graph.upload(playbook_folder, filename, docx_bytes)
    link = build_document_link(
        graph.hostname,
        secrets.get("site-relative-path") or "",
        username,
        _require(secrets, "playbook-folder-name"),
        filename,
    )
    elapsed = time.monotonic() - started
    _complete(
        secrets=secrets,
        email=email,
        job_name=job_name,
        greeting=greeting,
        link=link,
        elapsed=elapsed,
    )
    return {"filename": filename, "elapsed_seconds": elapsed, **stats}


def run_comparison_job(
    *,
    secrets: Mapping[str, str],
    playbook_name: str,
    tpa_name: str,
    email: str,
    username: str,
    run_id: str = "interactive",
    start: float | None = None,
    now: datetime | None = None,
) -> dict:
    started = start if start is not None else time.monotonic()
    graph = build_graph(secrets)
    job_name = "TPA comparison"
    greeting = _start_notifications(secrets, email, job_name, run_id)

    finalized_folder = secrets.get("finalized-playbook-folder") or "FinalizedPlaybooks"
    checksheet_bytes = graph.download(f"{finalized_folder}/{playbook_name}")
    tpa_folder = user_folder(username, _require(secrets, "tpa-folder-name"))
    tpa_bytes = graph.download(f"{tpa_folder}/{tpa_name}")
    llm = build_llm(secrets, "llm-deployment")
    result = tpa_comparison.run_comparison(
        tpa_bytes,
        tpa_name,
        checksheet_bytes,
        playbook_name,
        company_name=_require(secrets, "company-name"),
        llm=llm,
        di_endpoint=secrets.get("di-endpoint") or "",
        di_key=secrets.get("di-key") or "",
        now=now,
        first_name=email_notify.greeting_name(email),
    )
    commented_folder = user_folder(username, _require(secrets, "commented-folder-name"))
    graph.upload(commented_folder, result.filename, result.docx_bytes)
    link = build_document_link(
        graph.hostname,
        secrets.get("site-relative-path") or "",
        username,
        _require(secrets, "commented-folder-name"),
        result.filename,
    )
    elapsed = time.monotonic() - started
    _complete(
        secrets=secrets,
        email=email,
        job_name=job_name,
        greeting=greeting,
        link=link,
        elapsed=elapsed,
    )
    return {"filename": result.filename, "elapsed_seconds": elapsed, **result.stats}


__all__ = [
    "JobSettingsError",
    "build_graph",
    "build_llm",
    "run_checksheet_job",
    "run_comparison_job",
    "send_configured_email",
]
