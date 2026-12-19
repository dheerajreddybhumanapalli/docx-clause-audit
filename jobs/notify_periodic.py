"""Job C: periodic "still running" status emails.

Runs as a daemon thread started by the job's common start-up. It never blocks
the job; a monitoring failure produces one error email and stops the loop.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

import requests

from core import email_notify

logger = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS = 3600


class PeriodicError(RuntimeError):
    """The run status could not be read."""


def get_run_status(
    run_id: object,
    *,
    instance: str,
    token: str,
    timeout: float = 60.0,
    session: requests.Session | None = None,
) -> str:
    """Return the run's ``life_cycle_state`` (for example ``RUNNING``)."""
    url = f"{instance.rstrip('/')}/api/2.0/jobs/runs/get"
    try:
        response = (session or requests).get(
            url,
            params={"run_id": int(str(run_id))},
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )
    except (requests.RequestException, ValueError) as exc:
        raise PeriodicError(f"could not read run {run_id}: {exc}") from exc
    if response.status_code >= 400:
        raise PeriodicError(f"run status request failed with {response.status_code}")
    try:
        state = response.json().get("state") or {}
    except ValueError as exc:
        raise PeriodicError("run status response was not JSON") from exc
    return str(state.get("life_cycle_state") or "").upper()


def run_periodic(
    run_id: object,
    *,
    instance: str,
    token: str,
    email: str,
    job_name: str,
    sender: str,
    region: str,
    reply_to: str = "",
    interval_seconds: float = POLL_INTERVAL_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    status_fn: Callable[[], str] | None = None,
    send_fn: Callable[..., None] = email_notify.send_email,
    max_checks: int | None = None,
) -> None:
    """Send a status email every interval while the run reports RUNNING."""
    if str(run_id) == "interactive":
        return
    read_status = status_fn or (lambda: get_run_status(run_id, instance=instance, token=token))
    greeting = email_notify.greeting_name(email)
    checks = 0
    while True:
        sleep(interval_seconds)
        checks += 1
        try:
            status = read_status()
        except Exception as exc:  # monitoring must never crash the job
            logger.warning("periodic status check failed: %s", exc)
            try:
                subject, body = email_notify.monitoring_error_email(job_name, greeting)
                send_fn(
                    subject=subject,
                    body=body,
                    to=email,
                    sender=sender,
                    region=region,
                    reply_to=reply_to,
                )
            except Exception as mail_exc:  # pragma: no cover - network
                logger.warning("monitoring error email failed: %s", mail_exc)
            return
        if status != "RUNNING":
            return
        try:
            subject, body = email_notify.periodic_email(job_name, greeting)
            send_fn(
                subject=subject,
                body=body,
                to=email,
                sender=sender,
                region=region,
                reply_to=reply_to,
            )
        except Exception as exc:  # pragma: no cover - network
            logger.warning("periodic email failed: %s", exc)
        if max_checks is not None and checks >= max_checks:
            return


def start_periodic_thread(**kwargs) -> threading.Thread | None:
    """Start :func:`run_periodic` in a daemon thread (skipped when interactive)."""
    if str(kwargs.get("run_id")) == "interactive":
        return None
    thread = threading.Thread(target=run_periodic, kwargs=kwargs, daemon=True)
    thread.start()
    return thread
