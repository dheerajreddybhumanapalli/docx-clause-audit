# Databricks notebook source
"""Job C wrapper: periodic "still running" emails for another job run."""

from jobs.job_common import SECRET_KEYS, decode_params, load_secrets
from jobs.notify_periodic import run_periodic


def main(dbutils):
    params = decode_params(
        {
            "run_id": dbutils.widgets.get("run_id"),
            "email": dbutils.widgets.get("email"),
            "job_name": dbutils.widgets.get("job_name"),
        }
    )
    secrets = load_secrets(dbutils, SECRET_KEYS)
    run_periodic(
        params["run_id"],
        instance=secrets.get("databricks-instance") or "",
        token=secrets.get("databricks-token") or "",
        email=params["email"],
        job_name=params["job_name"],
        sender=secrets.get("ses-sender") or "",
        region=secrets.get("ses-region") or "",
        reply_to=secrets.get("ses-reply-to") or "",
    )


_runtime = globals().get("dbutils")
if _runtime is not None:
    main(_runtime)
