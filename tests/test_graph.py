from __future__ import annotations

import pytest

from core import graph
from core.graph import GraphClient, GraphError, join_path, normalize_path, quote_path, user_folder


class FakeResponse:
    def __init__(self, status=200, payload=None, content=b"", text=""):
        self.status_code = status
        self._payload = payload or {}
        self.content = content
        self.text = text or ""

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if not self.responses:
            raise AssertionError(f"unexpected request: {method} {url}")
        return self.responses.pop(0)


def make_client(session, **overrides):
    client = GraphClient(
        tenant_id="tenant",
        client_id="client",
        client_secret="secret",
        hostname="example.sharepoint.com",
        site_name="ExampleSite",
        site_relative_path="/sites/ExampleSite",
        project_root="/Shared Documents",
        session=session,
        sleep=lambda _seconds: None,
        **overrides,
    )
    client.token = lambda: "test-token"  # type: ignore[method-assign]
    return client


def test_normalize_path_strips_site_and_library_prefix():
    assert (
        normalize_path(
            "/sites/ExampleSite/Shared Documents/Users/taro/Templates/a.docx",
            "/sites/ExampleSite",
        )
        == "Users/taro/Templates/a.docx"
    )
    assert (
        normalize_path("Shared Documents/Finalized Playbooks/a.docx")
        == "Finalized Playbooks/a.docx"
    )
    assert normalize_path("https://example.sharepoint.com/sites/X/Shared%20Documents/A/b.docx") == (
        "A/b.docx"
    )
    assert normalize_path("", "/sites/X") == ""


def test_normalize_path_keeps_a_folder_named_like_the_root():
    assert normalize_path("Shared Documents/Shared Documents/a.docx") == "Shared Documents/a.docx"


def test_quote_path_encodes_segments_but_keeps_slashes():
    quoted = quote_path("Users/山田/TPA/契約 書 #1.docx")
    assert quoted.startswith("Users/")
    assert "山田" not in quoted
    assert quoted.count("/") == 3
    assert "%20" in quoted and "%23" in quoted


def test_join_path_and_user_folder():
    assert join_path("/Users/", "taro", "/TPA/") == "Users/taro/TPA"
    assert user_folder("taro", "TPA") == "Users/taro/TPA"


def test_drive_is_selected_by_name_not_index():
    session = FakeSession(
        [
            FakeResponse(payload={"id": "site-1"}),
            FakeResponse(
                payload={
                    "value": [
                        {"id": "wrong", "name": "Site Assets"},
                        {"id": "right", "name": "Documents"},
                    ]
                }
            ),
        ]
    )
    client = make_client(session)
    assert client.site_id() == "site-1"
    assert client.drive_id() == "right"
    assert client.drive_id() == "right"  # cached
    assert len(session.calls) == 2


def test_missing_document_library_raises():
    session = FakeSession(
        [
            FakeResponse(payload={"id": "site-1"}),
            FakeResponse(payload={"value": [{"id": "x", "name": "Site Pages"}]}),
        ]
    )
    client = make_client(session)
    with pytest.raises(GraphError):
        client.drive_id()


def test_list_files_returns_files_only_and_follows_pagination():
    session = FakeSession(
        [
            FakeResponse(payload={"id": "site-1"}),
            FakeResponse(payload={"value": [{"id": "d", "name": "Documents"}]}),
            FakeResponse(
                payload={
                    "value": [
                        {"name": "b.docx", "file": {}},
                        {"name": "subfolder", "folder": {}},
                    ],
                    "@odata.nextLink": "https://graph.microsoft.com/next",
                }
            ),
            FakeResponse(payload={"value": [{"name": "a.docx", "file": {}}]}),
        ]
    )
    client = make_client(session)
    assert client.list_files("Users/taro/TPA") == ["a.docx", "b.docx"]
    assert "/root:/Users/taro/TPA:/children" in session.calls[2][1]
    assert session.calls[3][1] == "https://graph.microsoft.com/next"


def test_download_returns_bytes():
    session = FakeSession(
        [
            FakeResponse(payload={"id": "site-1"}),
            FakeResponse(payload={"value": [{"id": "d", "name": "Documents"}]}),
            FakeResponse(content=b"docx-bytes"),
        ]
    )
    client = make_client(session)
    assert client.download("Shared Documents/Users/taro/a.docx") == b"docx-bytes"
    assert "/root:/Users/taro/a.docx:/content" in session.calls[2][1]


def test_upload_simple_put_and_encoded_name():
    session = FakeSession(
        [
            FakeResponse(payload={"id": "site-1"}),
            FakeResponse(payload={"value": [{"id": "d", "name": "Documents"}]}),
            FakeResponse(status=201),
        ]
    )
    client = make_client(session)
    client.upload("Users/taro/TPA", "契約 書.docx", b"data")
    method, url, kwargs = session.calls[2]
    assert method == "PUT"
    assert "契約" not in url
    assert kwargs["headers"]["Content-Type"] == "application/octet-stream"
    assert kwargs["data"] == b"data"


def test_upload_rejects_path_in_filename():
    client = make_client(FakeSession([]))
    with pytest.raises(GraphError):
        client.upload("Users/taro/TPA", "../evil.docx", b"x")


def test_large_upload_uses_a_session_and_chunks(monkeypatch):
    monkeypatch.setattr(graph, "SIMPLE_UPLOAD_LIMIT", 4)
    monkeypatch.setattr(graph, "UPLOAD_CHUNK", 4)
    session = FakeSession(
        [
            FakeResponse(payload={"id": "site-1"}),
            FakeResponse(payload={"value": [{"id": "d", "name": "Documents"}]}),
            FakeResponse(payload={"uploadUrl": "https://upload.example/session"}),
        ]
    )
    chunks = []

    class UploadResponse:
        status_code = 201
        text = ""

    def fake_put(url, data=None, headers=None, **_kwargs):
        chunks.append((url, data, headers["Content-Range"]))
        return UploadResponse()

    monkeypatch.setattr(graph.requests, "put", fake_put)
    client = make_client(session)
    client.upload("Users/taro/TPA", "big.docx", b"abcdefghij")
    assert [chunk[1] for chunk in chunks] == [b"abcd", b"efgh", b"ij"]
    assert chunks[0][2] == "bytes 0-3/10"
    assert chunks[-1][2] == "bytes 8-9/10"


def test_retries_transient_errors(monkeypatch):
    sleeps = []
    session = FakeSession(
        [
            FakeResponse(payload={"id": "site-1"}),
            FakeResponse(status=503, text="busy"),
            FakeResponse(payload={"value": [{"id": "d", "name": "Documents"}]}),
        ]
    )
    client = make_client(session)
    client._sleep = sleeps.append
    assert client.drive_id() == "d"
    assert sleeps == [1]


def test_error_does_not_leak_response_body(caplog):
    session = FakeSession([FakeResponse(status=403, text="secret tenant detail")])
    client = make_client(session)
    with pytest.raises(GraphError) as excinfo:
        client.site_id()
    assert "secret tenant detail" not in str(excinfo.value)
    assert "secret tenant detail" in caplog.text
