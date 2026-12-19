"""Environment loading and validation.

The web app calls :func:`load_settings` once per run. Every required value is
checked up front so a missing secret is a clear message rather than a failure in
the middle of a review.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from collections.abc import Mapping

DEFAULT_GRAPH_API_BASE = "https://graph.microsoft.com/v1.0"
DEFAULT_ALLOWED_EMAIL_DOMAIN = "@example.com"

REQUIRED_KEYS: tuple[str, ...] = (
    "COMPANY_NAME",
    "DATABRICKS_INSTANCE",
    "DATABRICKS_TOKEN",
    "JOB_ID_PLAYBOOK_GENERATION",
    "JOB_ID_TPA_COMPARISON",
    "TENANT_ID",
    "CLIENT_ID",
    "CLIENT_SECRET",
    "SHAREPOINT_HOSTNAME",
    "SITE_NAME",
    "SITE_URL",
    "SITE_RELATIVE_PATH",
    "PROJECT_ROOT",
    "TEMPLATE_FOLDER_NAME",
    "TPA_FOLDER_NAME",
    "PLAYBOOK_FOLDER_NAME",
    "COMMENTED_FOLDER_NAME",
    "FINALIZED_PLAYBOOK_FOLDER",
    "FEEDBACK_FOLDER",
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_API_KEY",
    "AZURE_OPENAI_API_VERSION",
    "AZURE_OPENAI_DEPLOYMENT",
    "AZURE_DI_ENDPOINT",
    "AZURE_DI_KEY",
    "ADMIN_PASSWORD",
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ConfigError(RuntimeError):
    """Raised when required configuration is absent or malformed."""

    def __init__(self, missing: tuple[str, ...] | list[str], detail: str = "") -> None:
        self.missing = tuple(missing)
        message = detail or "missing required configuration: " + ", ".join(self.missing)
        super().__init__(message)


@dataclass(frozen=True)
class Settings:
    """Validated application settings."""

    company_name: str
    databricks_instance: str
    databricks_token: str
    job_id_playbook_generation: int
    job_id_tpa_comparison: int
    tenant_id: str
    client_id: str
    client_secret: str
    sharepoint_hostname: str
    site_name: str
    site_url: str
    site_relative_path: str
    project_root: str
    graph_api_base: str
    template_folder_name: str
    tpa_folder_name: str
    playbook_folder_name: str
    commented_folder_name: str
    finalized_playbook_folder: str
    feedback_folder: str
    azure_openai_endpoint: str
    azure_openai_api_key: str
    azure_openai_api_version: str
    azure_openai_deployment: str
    azure_di_endpoint: str
    azure_di_key: str
    admin_password: str
    allowed_email_domain: str = DEFAULT_ALLOWED_EMAIL_DOMAIN
    logo_url: str = ""
    user_manual_url: str = ""
    feedback_form_url: str = ""
    support_contact_name: str = "Support"
    support_contact_email: str = ""
    ssl_cert_file: str = ""
    extras: Mapping[str, str] = field(default_factory=dict)

    @property
    def user_root(self) -> str:
        return "Users"


def missing_required(env: Mapping[str, str]) -> list[str]:
    """Names of required variables that are absent or blank."""
    return [key for key in REQUIRED_KEYS if not (env.get(key) or "").strip()]


def _as_int(env: Mapping[str, str], key: str) -> int:
    raw = (env.get(key) or "").strip()
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError((key,), f"{key} must be an integer, got {raw!r}") from exc


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read and validate settings.

    With no argument, ``.env`` is loaded first (never overriding real
    environment variables) and ``os.environ`` is used.
    """
    if env is None:
        try:
            from dotenv import load_dotenv

            load_dotenv(override=False)
        except ImportError:  # pragma: no cover - python-dotenv is a dependency
            pass
        env = os.environ

    missing = missing_required(env)
    if missing:
        raise ConfigError(missing)

    domain = (env.get("ALLOWED_EMAIL_DOMAIN") or DEFAULT_ALLOWED_EMAIL_DOMAIN).strip()
    if not domain.startswith("@"):
        domain = "@" + domain

    return Settings(
        company_name=env["COMPANY_NAME"].strip(),
        databricks_instance=env["DATABRICKS_INSTANCE"].strip().rstrip("/"),
        databricks_token=env["DATABRICKS_TOKEN"].strip(),
        job_id_playbook_generation=_as_int(env, "JOB_ID_PLAYBOOK_GENERATION"),
        job_id_tpa_comparison=_as_int(env, "JOB_ID_TPA_COMPARISON"),
        tenant_id=env["TENANT_ID"].strip(),
        client_id=env["CLIENT_ID"].strip(),
        client_secret=env["CLIENT_SECRET"].strip(),
        sharepoint_hostname=env["SHAREPOINT_HOSTNAME"].strip(),
        site_name=env["SITE_NAME"].strip(),
        site_url=env["SITE_URL"].strip(),
        site_relative_path=(env["SITE_RELATIVE_PATH"].strip() or "/"),
        project_root=env["PROJECT_ROOT"].strip(),
        graph_api_base=(env.get("GRAPH_API_BASE") or DEFAULT_GRAPH_API_BASE).strip().rstrip("/"),
        template_folder_name=env["TEMPLATE_FOLDER_NAME"].strip(),
        tpa_folder_name=env["TPA_FOLDER_NAME"].strip(),
        playbook_folder_name=env["PLAYBOOK_FOLDER_NAME"].strip(),
        commented_folder_name=env["COMMENTED_FOLDER_NAME"].strip(),
        finalized_playbook_folder=env["FINALIZED_PLAYBOOK_FOLDER"].strip(),
        feedback_folder=env["FEEDBACK_FOLDER"].strip(),
        azure_openai_endpoint=env["AZURE_OPENAI_ENDPOINT"].strip(),
        azure_openai_api_key=env["AZURE_OPENAI_API_KEY"].strip(),
        azure_openai_api_version=env["AZURE_OPENAI_API_VERSION"].strip(),
        azure_openai_deployment=env["AZURE_OPENAI_DEPLOYMENT"].strip(),
        azure_di_endpoint=env["AZURE_DI_ENDPOINT"].strip(),
        azure_di_key=env["AZURE_DI_KEY"].strip(),
        admin_password=env["ADMIN_PASSWORD"],
        allowed_email_domain=domain,
        logo_url=(env.get("LOGO_URL") or "").strip(),
        user_manual_url=(env.get("USER_MANUAL_URL") or "").strip(),
        feedback_form_url=(env.get("FEEDBACK_FORM_URL") or "").strip(),
        support_contact_name=(env.get("SUPPORT_CONTACT_NAME") or "Support").strip(),
        support_contact_email=(env.get("SUPPORT_CONTACT_EMAIL") or "").strip(),
        ssl_cert_file=(env.get("SSL_CERT_FILE") or "").strip(),
    )


def is_ascii(value: str) -> bool:
    return all(ord(char) < 128 for char in value)


def email_error(value: str, allowed_domain: str = DEFAULT_ALLOWED_EMAIL_DOMAIN) -> str | None:
    """Return an i18n key describing why ``value`` is not a valid email.

    ``None`` means the address is acceptable. Job parameters must be ASCII, so
    a non-ASCII address gets its own, more specific message.
    """
    value = (value or "").strip()
    if not value:
        return "email_invalid"
    if not is_ascii(value):
        return "email_not_ascii"
    domain = allowed_domain if allowed_domain.startswith("@") else "@" + allowed_domain
    if domain.lower() not in value.lower():
        return "email_invalid"
    if not _EMAIL_RE.match(value):
        return "email_invalid"
    return None


def is_valid_email(value: str, allowed_domain: str = DEFAULT_ALLOWED_EMAIL_DOMAIN) -> bool:
    return email_error(value, allowed_domain) is None
