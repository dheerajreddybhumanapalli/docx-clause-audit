"""Trigger background jobs through the Databricks Jobs API.

The API accepts only Latin-1 notebook parameters, so non-ASCII values (Japanese
file names, for example) travel as ``urlenc:<percent-encoded>`` and the job
decodes them immediately after reading its widgets.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from urllib.parse import quote, unquote

import requests

logger = logging.getLogger(__name__)

URLENC_PREFIX = "urlenc:"
RUN_NOW_PATH = "/api/2.0/jobs/run-now"


def encode_job_param(value: object) -> str:
    """Encode one notebook parameter for the Jobs API."""
    text = "" if value is None else str(value)
    if text.isascii():
        return text
    return URLENC_PREFIX + quote(text, safe="")


def decode_job_param(value: object) -> str:
    """Decode a notebook parameter; ASCII values pass through unchanged."""
    text = "" if value is None else str(value)
    if text.startswith(URLENC_PREFIX):
        return unquote(text[len(URLENC_PREFIX) :])
    return text


def encode_params(params: Mapping[str, object]) -> dict[str, str]:
    return {key: encode_job_param(value) for key, value in params.items()}


def trigger_job(
    *,
    instance: str,
    token: str,
    job_id: int,
    params: Mapping[str, object],
    timeout: float = 60.0,
    session: requests.Session | None = None,
) -> int | None:
    """Start a job and return its run id, or ``None`` on any failure.

    Failures are logged with the response body; the UI only ever sees a generic
    message plus the support contact.
    """
    url = f"{instance.rstrip('/')}{RUN_NOW_PATH}"
    payload = {"job_id": int(job_id), "notebook_params": encode_params(params)}
    try:
        response = (session or requests).post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        logger.error("job %s could not be triggered: %s", job_id, exc)
        return None
    if response.status_code >= 400:
        logger.error(
            "job %s trigger failed: %s %s", job_id, response.status_code, response.text[:1000]
        )
        return None
    try:
        run_id = response.json().get("run_id")
    except ValueError:
        logger.error("job %s trigger returned non-JSON: %s", job_id, response.text[:500])
        return None
    return int(run_id) if run_id is not None else None
