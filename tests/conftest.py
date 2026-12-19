"""Shared test helpers."""

from __future__ import annotations

import os

import pytest

REQUIRED_ENV = {
    "COMPANY_NAME": "Company",
    "DATABRICKS_INSTANCE": "https://example.cloud.databricks.com",
    "DATABRICKS_TOKEN": "token",
    "JOB_ID_PLAYBOOK_GENERATION": "11",
    "JOB_ID_TPA_COMPARISON": "22",
    "TENANT_ID": "tenant",
    "CLIENT_ID": "client",
    "CLIENT_SECRET": "secret",
    "SHAREPOINT_HOSTNAME": "example.sharepoint.com",
    "SITE_NAME": "ExampleSite",
    "SITE_URL": "https://example.sharepoint.com/sites/ExampleSite",
    "SITE_RELATIVE_PATH": "/sites/ExampleSite",
    "PROJECT_ROOT": "/Shared Documents",
    "TEMPLATE_FOLDER_NAME": "Templates",
    "TPA_FOLDER_NAME": "TPA",
    "PLAYBOOK_FOLDER_NAME": "Playbooks",
    "COMMENTED_FOLDER_NAME": "Commented",
    "FINALIZED_PLAYBOOK_FOLDER": "Finalized Playbooks",
    "FEEDBACK_FOLDER": "Feedback",
    "AZURE_OPENAI_ENDPOINT": "https://example.openai.azure.com",
    "AZURE_OPENAI_API_KEY": "key",
    "AZURE_OPENAI_API_VERSION": "2024-10-21",
    "AZURE_OPENAI_DEPLOYMENT": "chat",
    "AZURE_DI_ENDPOINT": "https://example.cognitiveservices.azure.com",
    "AZURE_DI_KEY": "key",
    "ADMIN_PASSWORD": "password",
}


@pytest.fixture
def env() -> dict[str, str]:
    return dict(REQUIRED_ENV)


@pytest.fixture(autouse=True)
def _clean_company(monkeypatch):
    """Keep tests independent of a developer's local .env."""
    monkeypatch.delenv("COMPANY_NAME", raising=False)
    yield
    os.environ.pop("COMPANY_NAME", None)
