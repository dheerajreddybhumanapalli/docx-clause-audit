from __future__ import annotations

import io

import pytest
from openpyxl import Workbook, load_workbook

from core.feedback import FEEDBACK_FILENAME, HEADERS, FeedbackError, append_feedback


class FakeGraph:
    def __init__(self, existing: bytes = b""):
        self.existing = existing
        self.uploads: list[tuple[str, str, bytes]] = []

    def download(self, path):
        if not self.existing:
            from core.graph import GraphError

            raise GraphError("not found")
        return self.existing

    def upload(self, folder, filename, data):
        self.uploads.append((folder, filename, data))


def workbook_bytes(rows=()):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(list(HEADERS))
    for row in rows:
        sheet.append(list(row))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_append_creates_the_workbook_with_headers():
    graph = FakeGraph()
    append_feedback(graph, "Feedback", "Taro", "Clear answer", 5)
    folder, filename, data = graph.uploads[0]
    assert folder == "Feedback"
    assert filename == FEEDBACK_FILENAME
    sheet = load_workbook(io.BytesIO(data)).active
    assert sheet is not None
    assert [cell.value for cell in sheet[1]] == list(HEADERS)
    assert [cell.value for cell in sheet[2]] == ["Taro", "Clear answer", 5]


def test_append_keeps_existing_rows():
    graph = FakeGraph(workbook_bytes([("Hanako", "Good", 4)]))
    append_feedback(graph, "Feedback", "Taro", "Clear answer", 5)
    sheet = load_workbook(io.BytesIO(graph.uploads[0][2])).active
    assert sheet is not None
    assert sheet.max_row == 3
    assert [cell.value for cell in sheet[2]] == ["Hanako", "Good", 4]
    assert [cell.value for cell in sheet[3]] == ["Taro", "Clear answer", 5]


def test_rating_out_of_range_is_rejected():
    with pytest.raises(FeedbackError):
        append_feedback(FakeGraph(), "Feedback", "Taro", "x", 0)


def test_upload_failure_becomes_feedback_error():
    class BrokenGraph(FakeGraph):
        def upload(self, folder, filename, data):
            from core.graph import GraphError

            raise GraphError("nope")

    with pytest.raises(FeedbackError):
        append_feedback(BrokenGraph(), "Feedback", "Taro", "x", 3)
