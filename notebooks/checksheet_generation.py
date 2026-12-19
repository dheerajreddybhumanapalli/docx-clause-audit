# Databricks notebook source
"""Job A wrapper: checksheet generation from a standard template.

Thin wrapper only: reads widgets/secrets, decodes parameters and calls
``jobs.notebook_jobs.run_checksheet_job``.
"""

from jobs.job_common import SECRET_KEYS, current_run_id, decode_params, load_secrets
from jobs.notebook_jobs import run_checksheet_job


def main(dbutils):
    params = decode_params(
        {
            "template_sharepoint_path": dbutils.widgets.get("template_sharepoint_path"),
            "email": dbutils.widgets.get("email"),
            "username_ws": dbutils.widgets.get("username_ws"),
        }
    )
    secrets = load_secrets(dbutils, SECRET_KEYS)
    return run_checksheet_job(
        secrets=secrets,
        template_name=params["template_sharepoint_path"],
        email=params["email"],
        username=params["username_ws"],
        run_id=current_run_id(dbutils),
    )


_runtime = globals().get("dbutils")
if _runtime is not None:
    main(_runtime)
