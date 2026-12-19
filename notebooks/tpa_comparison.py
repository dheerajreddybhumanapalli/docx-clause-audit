# Databricks notebook source
"""Job B wrapper: review a TPA against a finalized checksheet.

Thin wrapper only: reads widgets/secrets, decodes parameters and calls
``jobs.notebook_jobs.run_comparison_job``.
"""

from jobs.job_common import SECRET_KEYS, current_run_id, decode_params, load_secrets
from jobs.notebook_jobs import run_comparison_job


def main(dbutils):
    params = decode_params(
        {
            "playbook_sharepoint_path": dbutils.widgets.get("playbook_sharepoint_path"),
            "third_party_agreement_sharepoint_path": dbutils.widgets.get(
                "third_party_agreement_sharepoint_path"
            ),
            "email": dbutils.widgets.get("email"),
            "username_ws": dbutils.widgets.get("username_ws"),
        }
    )
    secrets = load_secrets(dbutils, SECRET_KEYS)
    return run_comparison_job(
        secrets=secrets,
        playbook_name=params["playbook_sharepoint_path"],
        tpa_name=params["third_party_agreement_sharepoint_path"],
        email=params["email"],
        username=params["username_ws"],
        run_id=current_run_id(dbutils),
    )


_runtime = globals().get("dbutils")
if _runtime is not None:
    main(_runtime)
