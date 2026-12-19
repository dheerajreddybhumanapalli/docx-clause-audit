from __future__ import annotations

import base64
import io

import pytest
from docx import Document

from core import doc_extract
from core.doc_extract import (
    ExtractionError,
    extract_docx_markdown,
    extract_docx_text,
    extract_for_checksheet,
    extract_for_review,
    is_extraction_error,
)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def make_docx() -> bytes:
    doc = Document()
    doc.add_paragraph("第1条（目的）")
    doc.add_paragraph("本契約の目的は次のとおりとする。")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "項目"
    table.cell(0, 1).text = "内容"
    table.cell(1, 0).text = "期間"
    table.cell(1, 1).text = "1年"
    doc.add_picture(io.BytesIO(PNG))
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def test_docx_text_has_paragraphs_then_tables_then_image_markers():
    text = extract_docx_text(make_docx())
    blocks = text.split("\n\n")
    assert blocks[0] == "第1条（目的）"
    assert blocks[1] == "本契約の目的は次のとおりとする。"
    assert "項目 | 内容" in blocks[2]
    assert "期間 | 1年" in blocks[3]
    assert blocks[-1] == "[IMAGE]"


def test_docx_markdown_renders_pipe_tables():
    markdown = extract_docx_markdown(make_docx())
    assert "第1条（目的）" in markdown
    assert "| 項目 | 内容 |" in markdown
    assert "| --- | --- |" in markdown
    assert "| 期間 | 1年 |" in markdown


def test_extraction_error_detection():
    assert is_extraction_error("")
    assert is_extraction_error("   ")
    assert is_extraction_error("ERROR: quota exceeded")
    assert not is_extraction_error("第1条 目的")


def test_extract_for_review_pdf_uses_document_intelligence(monkeypatch):
    calls = {}

    def fake_di(data, endpoint, key):
        calls["args"] = (data, endpoint, key)
        return "# markdown"

    monkeypatch.setattr(doc_extract, "extract_pdf_markdown", fake_di)
    assert extract_for_review(b"pdf", "contract.PDF", "endpoint", "key") == "# markdown"
    assert calls["args"] == (b"pdf", "endpoint", "key")


def test_extract_for_review_docx_uses_python_docx(monkeypatch):
    monkeypatch.setattr(
        doc_extract, "extract_pdf_markdown", lambda *_args: pytest.fail("DI should not be called")
    )
    assert "第1条" in extract_for_review(make_docx(), "contract.docx", "endpoint", "key")


def test_extract_for_review_rejects_other_types():
    with pytest.raises(ExtractionError):
        extract_for_review(b"x", "contract.txt", "e", "k")


def test_extract_for_checksheet_falls_back_to_docx_markdown_without_di():
    markdown = extract_for_checksheet(make_docx(), "checksheet.docx", "", "")
    assert "| 項目 | 内容 |" in markdown


def test_extract_for_checksheet_uses_di_when_configured(monkeypatch):
    monkeypatch.setattr(doc_extract, "extract_pdf_markdown", lambda *_: "| a | b |\n| --- | --- |")
    assert extract_for_checksheet(b"pdf", "checksheet.pdf", "e", "k").startswith("| a |")


def test_extract_for_checksheet_pdf_requires_di():
    with pytest.raises(ExtractionError):
        extract_for_checksheet(b"pdf", "checksheet.pdf", "", "")


def test_corrupt_docx_raises_extraction_error():
    with pytest.raises(ExtractionError):
        extract_docx_text(b"not a zip")
