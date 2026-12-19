from __future__ import annotations

from core.email_notify import (
    EmailError,
    build_document_link,
    completion_email,
    failure_email,
    greeting_name,
    send_email,
    start_email,
)


class FakeSes:
    def __init__(self):
        self.calls = []

    def send_raw_email(self, **kwargs):
        self.calls.append(kwargs)
        return {"MessageId": "1"}


def test_greeting_name_uses_the_first_token():
    assert greeting_name("taro.yamada@example.com") == "Taro"
    assert greeting_name("hanako_sato@example.com") == "Hanako"
    assert greeting_name("jiro+legal@example.com") == "Jiro"
    assert greeting_name("support@example.com") == "Support"


def test_document_link_encodes_japanese_segments():
    link = build_document_link(
        "example.sharepoint.com",
        "/sites/ExampleSite/",
        "taro",
        "Playbooks",
        "チェックシート #1.docx",
    )
    assert link.startswith(
        "https://example.sharepoint.com/sites/ExampleSite/Shared%20Documents/Users/taro/"
    )
    assert "チェックシート" not in link
    assert "%23" in link


def test_send_email_builds_a_raw_message():
    ses = FakeSes()
    send_email(
        subject="Review complete",
        body="<p>hello</p>",
        to="taro@example.com",
        sender="noreply@example.com",
        region="ap-northeast-1",
        reply_to="support@example.com",
        client=ses,
    )
    call = ses.calls[0]
    assert call["Source"] == "noreply@example.com"
    assert call["Destinations"] == ["taro@example.com"]
    raw = call["RawMessage"]["Data"]
    assert "Subject: Review complete" in raw
    assert "Reply-To: support@example.com" in raw
    assert "text/html" in raw


def test_send_email_plain_text():
    ses = FakeSes()
    send_email(
        subject="s",
        body="plain",
        to="a@example.com",
        sender="b@example.com",
        region="us-east-1",
        html=False,
        client=ses,
    )
    assert "text/plain" in ses.calls[0]["RawMessage"]["Data"]


def test_send_email_wraps_provider_errors():
    class Broken:
        def send_raw_email(self, **_kwargs):
            raise RuntimeError("SES down")

    try:
        send_email(
            subject="s",
            body="b",
            to="a@example.com",
            sender="b@example.com",
            region="us-east-1",
            client=Broken(),
        )
    except EmailError as exc:
        assert "SES" in str(exc)
    else:
        raise AssertionError("EmailError not raised")


def test_templates_include_the_essentials():
    subject, body = start_email("Checksheet generation", "Taro")
    assert "started" in subject
    assert "Taro" in body and "60 minutes" in body

    subject, body = completion_email(
        "TPA comparison", "Taro", "https://example.com/x", 90, "https://example.com/fb"
    )
    assert "completed" in subject
    assert "https://example.com/x" in body
    assert "1.5 minutes" in body
    assert "feedback" in body or "Tell us" in body

    subject, body = failure_email("TPA comparison", "Taro", "https://run", "support@example.com")
    assert "failed" in subject
    assert "https://run" in body
    assert "support@example.com" in body
