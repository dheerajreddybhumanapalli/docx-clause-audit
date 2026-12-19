"""Feedback collection in a SharePoint spreadsheet.

Each submission is appended to ``feedback_for_agreements_file.xlsx`` in the
configured feedback folder. The workbook is downloaded, updated in memory and
uploaded back, so the app needs no local state.
"""

from __future__ import annotations

import io
import logging

from core.graph import GraphError

logger = logging.getLogger(__name__)

FEEDBACK_FILENAME = "feedback_for_agreements_file.xlsx"
HEADERS = ("Name", "Feedback", "Star Rating")


class FeedbackError(RuntimeError):
    """The feedback spreadsheet could not be read or written."""


def append_feedback(
    graph,
    folder: str,
    name: str,
    feedback: str,
    rating: int,
    *,
    filename: str = FEEDBACK_FILENAME,
) -> None:
    """Append one row to the workbook in ``folder`` (created when missing)."""
    from openpyxl import Workbook, load_workbook

    if not 1 <= int(rating) <= 5:
        raise FeedbackError("rating must be between 1 and 5")
    try:
        existing = graph.download(f"{folder}/{filename}")
    except GraphError:
        existing = b""
    try:
        if existing:
            workbook = load_workbook(io.BytesIO(existing))
            sheet = workbook.active
        else:
            workbook = Workbook()
            sheet = workbook.active
            if sheet is None:  # pragma: no cover - openpyxl always has one sheet
                raise FeedbackError("the feedback workbook has no worksheet")
            sheet.title = "Feedback"
            sheet.append(list(HEADERS))
        if sheet is None:  # pragma: no cover - defensive for typed clients
            raise FeedbackError("the feedback workbook has no worksheet")
        if sheet.max_row == 1 and not sheet.cell(row=1, column=1).value:
            sheet.append(list(HEADERS))
        sheet.append([name, feedback, int(rating)])
        buffer = io.BytesIO()
        workbook.save(buffer)
    except Exception as exc:
        raise FeedbackError(f"the feedback workbook could not be updated: {exc}") from exc
    try:
        graph.upload(folder, filename, buffer.getvalue())
    except GraphError as exc:
        raise FeedbackError(f"the feedback workbook could not be saved: {exc}") from exc
