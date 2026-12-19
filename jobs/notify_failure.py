"""Job D: failure notification email."""

from __future__ import annotations

import logging
from collections.abc import Callable

import requests

from core import email_notify

logger = logging.getLogger(__name__)


def databricks_run_link(instance: str, job_id: object, run_id: object) -> str:
    if not instance or not job_id or str(run_id) == "interactive":
        return ""
    return f"{instance.rstrip('/')}/#job/{job_id}/run/{run_id}"


def fetch_failure_reason(
    run_id: object,
    *,
    instance: str,
    token: str,
    timeout: float = 60.0,
    session: requests.Session | None = None,
) -> str:
    """Best-effort failure message for the run's own identity (no PAT)."""
    if str(run_id) == "interactive":
        return ""
    try:
        response = (session or requests).get(
            f"{instance.rstrip('/')}/api/2.0/jobs/runs/get",
            params={"run_id": int(str(run_id))},
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )
        if response.status_code >= 400:
            return ""
        state = response.json().get("state") or {}
        return str(state.get("state_message") or "")[:500]
    except Exception as exc:  # pragma: no cover - network
        logger.info("failure reason unavailable: %s", exc)
        return ""


def notify_failure(
    email: str,
    job_name: str,
    *,
    instance: str,
    token: str = "",
    run_id: object = "interactive",
    job_id: object = "",
    sender: str,
    region: str,
    reply_to: str = "",
    support_contact: str = "",
    send_fn: Callable[..., None] = email_notify.send_email,
    sleep=None,
) -> bool:
    """Send the short failure email; returns True when SES accepted it."""
    del sleep  # kept for signature symmetry with the job runtime
    greeting = email_notify.greeting_name(email)
    subject, body = email_notify.failure_email(
        job_name,
        greeting,
        run_link=databricks_run_link(instance, job_id, run_id),
        support_contact=support_contact,
    )
    try:
        send_fn(
            subject=subject,
            body=body,
            to=email,
            sender=sender,
            region=region,
            reply_to=reply_to,
        )
    except Exception as exc:
        logger.error("failure notification could not be sent: %s", exc)
        return False
    return True
