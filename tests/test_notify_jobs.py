from __future__ import annotations

import pytest

from core.jobs import encode_job_param
from jobs import job_common, notify_failure, notify_periodic


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def test_get_run_status_reads_life_cycle_state():
    session = FakeSession(FakeResponse(payload={"state": {"life_cycle_state": "running"}}))
    assert (
        notify_periodic.get_run_status(
            "7",
            instance="https://example.databricks.com",
            token="tok",
            session=session,  # pyright: ignore[reportArgumentType]
        )
        == "RUNNING"
    )
    assert session.calls[0][1]["params"] == {"run_id": 7}
    assert session.calls[0][1]["headers"]["Authorization"] == "Bearer tok"


def test_get_run_status_raises_on_error():
    session = FakeSession(FakeResponse(status_code=500))
    with pytest.raises(notify_periodic.PeriodicError):
        notify_periodic.get_run_status(
            "7",
            instance="https://example.databricks.com",
            token="tok",
            session=session,  # pyright: ignore[reportArgumentType]
        )


def test_run_periodic_sends_while_running_then_stops():
    statuses = iter(["RUNNING", "RUNNING", "SUCCESS"])
    sleeps: list[float] = []
    sent: list[dict] = []
    notify_periodic.run_periodic(
        "42",
        instance="https://example.databricks.com",
        token="tok",
        email="taro.yamada@example.com",
        job_name="TPA comparison",
        sender="no-reply@example.com",
        region="ap-northeast-1",
        interval_seconds=3600,
        sleep=sleeps.append,
        status_fn=lambda: next(statuses),
        send_fn=lambda **kwargs: sent.append(kwargs),
    )
    assert sleeps == [3600, 3600, 3600]
    assert len(sent) == 2
    assert all(message["to"] == "taro.yamada@example.com" for message in sent)


def test_run_periodic_sends_monitoring_error_email_and_stops():
    sent: list[dict] = []

    def failing_status():
        raise RuntimeError("network down")

    notify_periodic.run_periodic(
        "42",
        instance="",
        token="",
        email="taro@example.com",
        job_name="TPA comparison",
        sender="no-reply@example.com",
        region="ap-northeast-1",
        interval_seconds=1,
        sleep=lambda _seconds: None,
        status_fn=failing_status,
        send_fn=lambda **kwargs: sent.append(kwargs),
    )
    assert len(sent) == 1
    assert "status check failed" in sent[0]["subject"]


def test_periodic_is_skipped_when_interactive():
    slept: list[float] = []
    notify_periodic.run_periodic(
        "interactive",
        instance="",
        token="",
        email="taro@example.com",
        job_name="job",
        sender="s",
        region="r",
        sleep=slept.append,
        send_fn=lambda **_: None,
    )
    assert slept == []
    assert (
        notify_periodic.start_periodic_thread(
            run_id="interactive",
            instance="",
            token="",
            email="taro@example.com",
            job_name="job",
            sender="s",
            region="r",
        )
        is None
    )


def test_notify_failure_sends_link_and_support_and_swallows_send_errors():
    sent: list[dict] = []
    assert notify_failure.notify_failure(
        "taro@example.com",
        "TPA comparison",
        instance="https://example.databricks.com",
        run_id="9",
        job_id="123",
        sender="no-reply@example.com",
        region="ap-northeast-1",
        support_contact="support@example.com",
        send_fn=lambda **kwargs: sent.append(kwargs),
    )
    assert len(sent) == 1
    assert "TPA comparison failed" in sent[0]["subject"]
    assert "https://example.databricks.com/#job/123/run/9" in sent[0]["body"]
    assert "support@example.com" in sent[0]["body"]

    def broken_send(**kwargs):
        raise RuntimeError("SES down")

    assert not notify_failure.notify_failure(
        "taro@example.com",
        "job",
        instance="",
        sender="s",
        region="r",
        send_fn=broken_send,
    )


def test_decode_params_and_secret_loading():
    encoded = encode_job_param("第3条.docx")
    assert job_common.decode_params({"file": encoded, "plain": "abc"}) == {
        "file": "第3条.docx",
        "plain": "abc",
    }

    class Secrets:
        def __init__(self):
            self.calls = []

        def get(self, scope, key):
            self.calls.append((scope, key))
            return f"{scope}:{key}"

    class Dbutils:
        def __init__(self):
            self.secrets = Secrets()

    dbutils = Dbutils()
    values = job_common.load_secrets(dbutils, ("company-name", "site-name"))
    assert values["company-name"].endswith("company-name")
    assert len(dbutils.secrets.calls) == 2
    assert job_common.SCOPES["company-name"] == job_common.DEFAULT_SECRET_SCOPE


def test_current_run_id_falls_back_to_interactive():
    assert job_common.current_run_id(object()) == "interactive"
