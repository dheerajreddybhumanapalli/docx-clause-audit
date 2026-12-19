"""Document text extraction: Azure AI Document Intelligence and pure python-docx.

PDFs always go through Document Intelligence (``prebuilt-layout``, markdown
output). DOCX files can go through either path: the in-app single review uses
python-docx so it stays cheap, while the checksheet/comparison jobs use Document
Intelligence markdown so tables survive.
"""

from __future__ import annotations

import io

from docx import Document
from docx.oxml.ns import qn

IMAGE_MARKER = "[IMAGE]"


class ExtractionError(RuntimeError):
    """Extraction failed or returned no usable text."""


def is_extraction_error(text: str) -> bool:
    """True when a Document Intelligence result is an error marker or empty."""
    stripped = (text or "").strip()
    return not stripped or stripped.upper().startswith("ERROR")


def extract_pdf_markdown(data: bytes, endpoint: str, key: str) -> str:
    """Run ``prebuilt-layout`` and return markdown.

    The Azure SDK is imported lazily so the rest of the package works without it.
    """
    try:
        from azure.ai.documentintelligence import DocumentIntelligenceClient
        from azure.ai.documentintelligence.models import (
            AnalyzeDocumentRequest,
            DocumentContentFormat,
        )
        from azure.core.credentials import AzureKeyCredential
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise ExtractionError("azure-ai-documentintelligence is not installed") from exc

    try:
        client = DocumentIntelligenceClient(endpoint=endpoint, credential=AzureKeyCredential(key))
        poller = client.begin_analyze_document(
            "prebuilt-layout",
            AnalyzeDocumentRequest(bytes_source=data),
            output_content_format=DocumentContentFormat.MARKDOWN,
        )
        result = poller.result()
    except Exception as exc:  # network/credential errors from the SDK
        raise ExtractionError(f"Document Intelligence failed: {exc}") from exc
    content = getattr(result, "content", "") or ""
    if is_extraction_error(content):
        raise ExtractionError("Document Intelligence returned no text")
    return content


def _image_count(doc) -> int:
    blips = doc.element.body.xpath(".//*[local-name()='blip']")
    if blips:
        return len(blips)
    return len(doc.inline_shapes)


def extract_docx_text(data: bytes) -> str:
    """Paragraphs, then table cells, then one ``[IMAGE]`` marker per image."""
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise ExtractionError(f"the DOCX could not be opened: {exc}") from exc

    blocks: list[str] = []
    blocks.extend(p.text.strip() for p in doc.paragraphs if p.text.strip())
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                blocks.append(" | ".join(cells))
    blocks.extend([IMAGE_MARKER] * _image_count(doc))
    return "\n\n".join(blocks)


def extract_docx_markdown(data: bytes) -> str:
    """Render a DOCX as markdown in body order, keeping tables as pipe tables."""
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise ExtractionError(f"the DOCX could not be opened: {exc}") from exc

    blocks: list[str] = []
    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            text = "".join(node.text or "" for node in child.iter(qn("w:t"))).strip()
            if text:
                blocks.append(text)
        elif child.tag == qn("w:tbl"):
            rows: list[str] = []
            for tr in child.iter(qn("w:tr")):
                cells = []
                for tc in tr.iter(qn("w:tc")):
                    cell_text = " ".join(
                        "".join(node.text or "" for node in p.iter(qn("w:t"))).strip()
                        for p in tc.iter(qn("w:p"))
                    ).strip()
                    cells.append(cell_text.replace("|", "\\|"))
                rows.append("| " + " | ".join(cells) + " |")
                if len(rows) == 1:
                    rows.append("| " + " | ".join("---" for _ in cells) + " |")
            if rows:
                blocks.append("\n".join(rows))
    return "\n\n".join(blocks)


def extract_for_review(data: bytes, filename: str, endpoint: str, key: str) -> str:
    """Extraction used by the in-app single contract review."""
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        return extract_pdf_markdown(data, endpoint, key)
    if name.endswith(".docx"):
        return extract_docx_text(data)
    raise ExtractionError("only PDF and DOCX files are supported")


def extract_for_checksheet(data: bytes, filename: str, endpoint: str, key: str) -> str:
    """Extraction for the checksheet/comparison jobs: DI markdown for both formats.

    Falls back to python-docx markdown for DOCX when no Document Intelligence
    endpoint is configured, which keeps local development and tests functional.
    """
    name = (filename or "").lower()
    if not name.endswith((".pdf", ".docx")):
        raise ExtractionError("only PDF and DOCX files are supported")
    if endpoint and key:
        text = extract_pdf_markdown(data, endpoint, key)
        if is_extraction_error(text):
            raise ExtractionError("Document Intelligence returned no text")
        return text
    if name.endswith(".docx"):
        return extract_docx_markdown(data)
    raise ExtractionError("Document Intelligence is required for PDF files")
