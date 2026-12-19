from __future__ import annotations

import pytest

from core.config import (
    ConfigError,
    email_error,
    is_ascii,
    is_valid_email,
    load_settings,
    missing_required,
)


def test_missing_required_lists_every_absent_name(env):
    env.pop("ADMIN_PASSWORD")
    env["AZURE_DI_KEY"] = "   "
    assert missing_required(env) == ["AZURE_DI_KEY", "ADMIN_PASSWORD"]


def test_load_settings_reads_and_normalises(env):
    env["DATABRICKS_INSTANCE"] = "https://example.cloud.databricks.com/"
    env["ALLOWED_EMAIL_DOMAIN"] = "example.com"
    settings = load_settings(env)
    assert settings.company_name == "Company"
    assert settings.databricks_instance == "https://example.cloud.databricks.com"
    assert settings.job_id_playbook_generation == 11
    assert settings.allowed_email_domain == "@example.com"
    assert settings.graph_api_base == "https://graph.microsoft.com/v1.0"


def test_load_settings_fails_fast_on_missing(env):
    del env["CLIENT_SECRET"]
    with pytest.raises(ConfigError) as excinfo:
        load_settings(env)
    assert excinfo.value.missing == ("CLIENT_SECRET",)


def test_load_settings_rejects_non_numeric_job_id(env):
    env["JOB_ID_TPA_COMPARISON"] = "not-a-number"
    with pytest.raises(ConfigError):
        load_settings(env)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("taro.yamada@example.com", None),
        ("TARO@EXAMPLE.COM", None),
        ("", "email_invalid"),
        ("taro@other.com", "email_invalid"),
        ("taro.example.com", "email_invalid"),
        ("taro@example", "email_invalid"),
        ("山田@example.com", "email_not_ascii"),
    ],
)
def test_email_error(value, expected):
    assert email_error(value, "@example.com") == expected


def test_email_domain_without_at_is_accepted():
    assert is_valid_email("a@example.com", "example.com")


def test_is_ascii():
    assert is_ascii("abc@example.com")
    assert not is_ascii("山田@example.com")
