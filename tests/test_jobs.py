from __future__ import annotations

from core.jobs import decode_job_param, encode_job_param, encode_params, trigger_job


class FakeResponse:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def test_ascii_params_pass_through():
    assert encode_job_param("report.docx") == "report.docx"
    assert decode_job_param("report.docx") == "report.docx"


def test_japanese_params_round_trip():
    encoded = encode_job_param("契約書 2024#1.docx")
    assert encoded.startswith("urlenc:")
    assert encoded.isascii()
    assert decode_job_param(encoded) == "契約書 2024#1.docx"


def test_encoding_is_idempotent_for_already_encoded_values():
    encoded = encode_job_param("契約書.docx")
    assert decode_job_param(encode_job_param(decode_job_param(encoded))) == "契約書.docx"


def test_encode_params_covers_every_value():
    params = encode_params({"file": "契約.docx", "email": "a@example.com"})
    assert params["file"].startswith("urlenc:")
    assert params["email"] == "a@example.com"


def test_trigger_job_returns_run_id():
    session = FakeSession(FakeResponse(payload={"run_id": 4242}))
    run_id = trigger_job(
        instance="https://example.cloud.databricks.com/",
        token="token",
        job_id=7,
        params={"template_sharepoint_path": "契約.docx"},
        session=session,
    )
    assert run_id == 4242
    url, kwargs = session.calls[0]
    assert url == "https://example.cloud.databricks.com/api/2.0/jobs/run-now"
    assert kwargs["headers"]["Authorization"] == "Bearer token"
    assert kwargs["json"]["job_id"] == 7
    assert kwargs["json"]["notebook_params"]["template_sharepoint_path"].startswith("urlenc:")


def test_trigger_job_returns_none_on_http_error():
    session = FakeSession(FakeResponse(status=500, text="boom"))
    assert (
        trigger_job(instance="https://x", token="t", job_id=1, params={}, session=session) is None
    )


def test_trigger_job_returns_none_on_network_error():
    class Broken:
        def post(self, *_args, **_kwargs):
            import requests

            raise requests.ConnectionError("no network")

    assert (
        trigger_job(instance="https://x", token="t", job_id=1, params={}, session=Broken()) is None
    )


def test_trigger_job_returns_none_on_non_json():
    session = FakeSession(FakeResponse(text="not json"))
    session.response.json = lambda: (_ for _ in ()).throw(ValueError("bad"))
    assert (
        trigger_job(instance="https://x", token="t", job_id=1, params={}, session=session) is None
    )
