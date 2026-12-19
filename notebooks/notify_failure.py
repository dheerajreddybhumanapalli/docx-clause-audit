# Databricks notebook source
"""Job D wrapper: short failure notification email."""

from jobs.job_common import SECRET_KEYS, decode_params, load_secrets
from jobs.notify_failure import notify_failure


def main(dbutils):
    params = decode_params(
        {
            "email": dbutils.widgets.get("email"),
            "job_name": dbutils.widgets.get("job_name"),
            "run_id": dbutils.widgets.get("run_id"),
            "job_id": dbutils.widgets.get("job_id"),
        }
    )
    secrets = load_secrets(dbutils, SECRET_KEYS)
    support = (
        f"{secrets.get('support-contact-name') or 'Support'} "
        f"<{secrets.get('support-contact-email') or ''}>"
    ).strip()
    notify_failure(
        params["email"],
        params["job_name"],
        instance=secrets.get("databricks-instance") or "",
        token=secrets.get("databricks-token") or "",
        run_id=params["run_id"],
        job_id=params["job_id"],
        sender=secrets.get("ses-sender") or "",
        region=secrets.get("ses-region") or "",
        reply_to=secrets.get("ses-reply-to") or "",
        support_contact=support,
    )


_runtime = globals().get("dbutils")
if _runtime is not None:
    main(_runtime)
