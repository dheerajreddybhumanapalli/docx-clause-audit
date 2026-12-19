"""Job A — turn a standard contract template into a checksheet.

The template is split on Japanese article markers, each chunk is sent to the
LLM to extract explicit contractual obligations as JSON rows, duplicates are
removed, rows are natural-sorted by clause number and the result is written as
a Word table. All deterministic work (chunking, dedupe, sorting, DOCX layout)
lives here; only extraction is delegated to the model.
"""

from __future__ import annotations

import io
import json
import logging
import re
import time
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt

from core import doc_extract

logger = logging.getLogger(__name__)

ARTICLE_SPLIT = re.compile(r"(?=第\s*[0-9０-９]+\s*条)")
CHUNK_SIZE = 5000
CHUNK_OVERLAP = 800
MAX_OUTPUT_TOKENS = 16000
MAX_RETRIES = 3
RETRY_PAUSE = 2.0
FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)

HEADERS = [
    "No",
    "条項番号",
    "条項名",
    "契約条件",
    "要件",
    "チェック項目",
    "重要度",
    "合格基準",
    "レビュアーコメント",
]


def sanitize_filename(name: str) -> str:
    """Make a base name safe for SharePoint/Graph and the local filesystem."""
    cleaned = re.sub(r'[\\/*?:"<>|#%]', "_", name)
    return re.sub(r"\s+", "_", cleaned).strip("_") or "document"


def split_chunks(
    text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP
) -> list[str]:
    """Split on article markers, then window articles longer than ``chunk_size``."""
    if not text or not text.strip():
        return []
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than the chunk size")
    articles = [part.strip() for part in ARTICLE_SPLIT.split(text) if part.strip()]
    if len(articles) > 1 and not ARTICLE_SPLIT.match(articles[0]):
        articles[1] = articles[0] + "\n" + articles[1]
        articles = articles[1:]
    chunks: list[str] = []
    for article in articles:
        if len(article) <= chunk_size:
            chunks.append(article)
            continue
        start = 0
        while start < len(article):
            end = min(start + chunk_size, len(article))
            chunk = article[start:end].strip()
            if chunk:
                chunks.append(chunk)
            if end >= len(article):
                break
            start = end - overlap
    return chunks


def build_system_prompt(company_name: str) -> str:
    """Japanese system prompt for obligation extraction."""
    return f"""あなたは{company_name}のシニア法務担当者であり、医薬品・臨床試験に関する契約書をレビューします。
与えられた契約書の抜粋から、明示的に記載された契約上の義務のみを抽出してください。

厳守事項:
- 抜粋に明示的に書かれている義務だけを抽出すること。推測、創作、要約、言い換えは禁止です。
- 条項番号、条項名、記載順を原文どおりに保持すること。
- 1つの条項に複数の義務がある場合は、条項番号を繰り返して行を分けること。
- 抜粋から条項番号をどうしても特定できない場合に限り、clause_number を空にしてください。
- JSONのキーは英語、値は自然な日本語の法務表現にしてください。
- checklist_questions の各質問は「〜されているか。」という形式にしてください。
- source_excerpt には根拠となる原文の文をそのまま記載してください。
- criticality には重要度（例: 必須、重要、推奨）を記載してください。
- 出力はJSONのみとし、マークダウンや説明文を含めないでください。

出力形式（JSON配列。各要素は1つの明示的な契約上の義務を表す）:
[{{"clause_number":"第2条","clause_title":"…","contract_term":"…","requirement":"…","checklist_questions":["…されているか。"],"pass_criteria":"…","source_excerpt":"…","criticality":"必須"}}]"""


def build_user_prompt(chunk_text: str) -> str:
    """User prompt with the chunk, a one-row example and self-validation."""
    example = json.dumps(
        {
            "clause_number": "第2条",
            "clause_title": "秘密保持",
            "contract_term": "秘密保持義務",
            "requirement": "受領者は秘密情報を第三者に開示してはならない。",
            "checklist_questions": ["秘密情報の第三者開示が禁止されているか。"],
            "pass_criteria": "第三者への開示を禁止する条項があること。",
            "source_excerpt": "受領者は、秘密情報を第三者に開示してはならない。",
            "criticality": "必須",
        },
        ensure_ascii=False,
    )
    return f"""以下の契約書の抜粋から、明示的な契約上の義務をすべて抽出し、JSON配列のみを返してください。

# 契約書の抜粋
<<<CHUNK
{chunk_text}
CHUNK>>>

# 出力例（1行分）
{example}

# 出力前の自己確認
- 明示的な義務のみを抽出したか。
- 条項番号を原文どおり保持したか。
- 記載順を保持したか。
- 推測や創作をしていないか。
- 有効なJSONのみを出力したか。"""


def strip_fences(text: str) -> str:
    return FENCE.sub("", (text or "").strip()).strip()


def parse_json_rows(text: str) -> list[dict]:
    """Parse a model reply into a list of row dicts.

    Accepts a bare array or ``{"checklist": [...]}``; strips code fences.
    Raises :class:`ValueError` when the reply is not usable JSON.
    """
    cleaned = strip_fences(text)
    if not cleaned:
        raise ValueError("empty reply")
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start = min(
            (index for index in (cleaned.find("["), cleaned.find("{")) if index != -1),
            default=-1,
        )
        end = max(cleaned.rfind("]"), cleaned.rfind("}"))
        if start == -1 or end <= start:
            raise ValueError("no JSON found") from None
        try:
            data = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON: {exc}") from exc
    if isinstance(data, dict):
        data = data.get("checklist")
    if not isinstance(data, list):
        raise ValueError("expected a JSON array or an object with a checklist array")
    return [row for row in data if isinstance(row, dict)]


def _string_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def normalize_row(row: dict, chunk_id: int) -> dict:
    """Ensure every expected field exists and add the row id/chunk id."""
    return {
        "id": str(uuid.uuid4()),
        "chunk_id": chunk_id,
        "clause_number": str(row.get("clause_number") or "").strip(),
        "clause_title": str(row.get("clause_title") or "").strip(),
        "contract_term": str(row.get("contract_term") or "").strip(),
        "requirement": str(row.get("requirement") or "").strip(),
        "checklist_questions": _string_list(row.get("checklist_questions")),
        "pass_criteria": str(row.get("pass_criteria") or "").strip(),
        "source_excerpt": str(row.get("source_excerpt") or "").strip(),
        "criticality": str(row.get("criticality") or "").strip(),
    }


def extract_chunk(
    chunk_text: str,
    chunk_id: int,
    *,
    company_name: str,
    call_llm,
    sleep=time.sleep,
    retries: int = MAX_RETRIES,
) -> tuple[list[dict], bool]:
    """Extract rows for one chunk. Returns ``(rows, failed)``.

    A reply that cannot be parsed yields an empty list (and is logged); a call
    that keeps failing is reported as failed so the job can continue.
    """
    system_prompt = build_system_prompt(company_name)
    user_prompt = build_user_prompt(chunk_text)
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            reply = call_llm(system_prompt, user_prompt, MAX_OUTPUT_TOKENS)
        except Exception as exc:  # transport/model errors are retried
            last_error = exc
            logger.warning("chunk %s attempt %s failed: %s", chunk_id, attempt + 1, exc)
            if attempt < retries - 1:
                sleep(RETRY_PAUSE)
            continue
        try:
            rows = parse_json_rows(reply)
        except ValueError as exc:
            logger.warning("chunk %s returned unparseable JSON: %s", chunk_id, exc)
            return [], False
        return [normalize_row(row, chunk_id) for row in rows], False
    logger.error("chunk %s failed after %s attempts: %s", chunk_id, retries, last_error)
    return [], True


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def dedupe_rows(rows: list[dict]) -> list[dict]:
    """Drop duplicate obligations, keeping the first occurrence."""
    seen: set[tuple] = set()
    kept: list[dict] = []
    for row in rows:
        questions = tuple(sorted(_norm(q) for q in row.get("checklist_questions") or []))
        key = (_norm(row.get("contract_term", "")), _norm(row.get("requirement", "")), questions)
        if key in seen:
            continue
        seen.add(key)
        kept.append(row)
    return kept


def natural_key(value: str) -> tuple:
    """Natural sort key: full-width digits fold, numeric runs compare as numbers."""
    text = unicodedata.normalize("NFKC", value or "").strip().lower()
    tokens = re.findall(r"\d+|\D+", text)
    key = []
    for token in tokens:
        if token.isdigit():
            key.append((0, int(token), ""))
        else:
            key.append((1, 0, token))
    return tuple(key)


def clause_sort_key(row: dict) -> tuple:
    clause = row.get("clause_number", "") or ""
    empty = 0 if clause.strip() else 1
    return (
        empty,
        natural_key(clause),
        natural_key(row.get("contract_term", "") or ""),
        natural_key(row.get("requirement", "") or ""),
    )


def sort_rows(rows: list[dict]) -> list[dict]:
    """Sort by clause number naturally, then contract term; stable for ties."""
    return sorted(rows, key=clause_sort_key)


def _set_font(run, size: int = 10) -> None:
    run.font.name = "Calibri"
    run.font.size = Pt(size)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:ascii"), "Calibri")
    rfonts.set(qn("w:hAnsi"), "Calibri")
    rfonts.set(qn("w:eastAsia"), "Yu Gothic")


def _clear_cell(cell):
    for paragraph in cell.paragraphs[1:]:
        paragraph._element.getparent().remove(paragraph._element)
    first = cell.paragraphs[0]
    for run in list(first.runs):
        run._element.getparent().remove(run._element)
    return first


def _write_cell(cell, text: str, *, bold: bool = False) -> None:
    paragraph = _clear_cell(cell)
    run = paragraph.add_run(text)
    run.bold = bold
    _set_font(run)


def write_checksheet_docx(rows: list[dict], company_name: str) -> bytes:
    """Render the checksheet table and return the .docx bytes."""
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10)
    normal.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Yu Gothic")

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title.add_run(f"{company_name} Contract Compliance Checksheet")
    title_run.bold = True
    _set_font(title_run, 14)

    total = doc.add_paragraph()
    total_run = total.add_run(f"Total Checklist Items : {len(rows)}")
    _set_font(total_run)

    table = doc.add_table(rows=1, cols=len(HEADERS))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for index, header in enumerate(HEADERS):
        _write_cell(table.rows[0].cells[index], header, bold=True)

    for number, row in enumerate(rows, start=1):
        cells = table.add_row().cells
        _write_cell(cells[0], str(number))
        _write_cell(cells[1], row.get("clause_number", ""))
        _write_cell(cells[2], row.get("clause_title", ""))
        _write_cell(cells[3], row.get("contract_term", ""))
        requirement_cell = cells[4]
        req_paragraph = _clear_cell(requirement_cell)
        req_run = req_paragraph.add_run(row.get("requirement", ""))
        _set_font(req_run)
        excerpt = row.get("source_excerpt", "")
        if excerpt:
            second = requirement_cell.add_paragraph()
            excerpt_run = second.add_run(f"根拠: {excerpt}")
            _set_font(excerpt_run)

        questions_cell = cells[5]
        _clear_cell(questions_cell)
        questions = row.get("checklist_questions") or []
        if not questions:
            questions = ["（確認項目なし）"]
        for index, question in enumerate(questions, start=1):
            paragraph = (
                questions_cell.paragraphs[0] if index == 1 else questions_cell.add_paragraph()
            )
            run = paragraph.add_run(f"Q{index}: {question}")
            _set_font(run)

        _write_cell(cells[6], row.get("criticality", ""))
        _write_cell(cells[7], "☐ PASS ☐ FAIL ☐ PARTIAL")
        _write_cell(cells[8], "")

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def output_filename(template_name: str, first_name: str, when: datetime | None = None) -> str:
    """``Playbook_Checksheet_<base>_<timestamp>_run_by_<first>.docx``."""
    when = when or datetime.now(timezone.utc)
    base = sanitize_filename(Path(template_name).stem)
    stamp = when.strftime("%Y%m%d_%H%M%S")
    who = sanitize_filename(first_name or "user")
    return f"Playbook_Checksheet_{base}_{stamp}_run_by_{who}.docx"


def generate_checksheet(
    template_bytes: bytes,
    template_name: str,
    *,
    company_name: str,
    call_llm,
    di_endpoint: str = "",
    di_key: str = "",
    sleep=time.sleep,
) -> tuple[bytes, dict]:
    """Run the full Job A pipeline on one template; returns ``(docx_bytes, stats)``."""
    text = doc_extract.extract_for_checksheet(template_bytes, template_name, di_endpoint, di_key)
    if doc_extract.is_extraction_error(text):
        raise doc_extract.ExtractionError("the template produced no text")

    chunks = split_chunks(text)
    all_rows: list[dict] = []
    failed_chunks: list[int] = []
    for chunk_id, chunk in enumerate(chunks, start=1):
        rows, failed = extract_chunk(
            chunk,
            chunk_id,
            company_name=company_name,
            call_llm=call_llm,
            sleep=sleep,
        )
        if failed:
            failed_chunks.append(chunk_id)
        all_rows.extend(rows)

    deduped = dedupe_rows(all_rows)
    sorted_rows = sort_rows(deduped)
    docx_bytes = write_checksheet_docx(sorted_rows, company_name)
    stats = {
        "chunks": len(chunks),
        "extracted_rows": len(all_rows),
        "rows": len(sorted_rows),
        "failed_chunks": failed_chunks,
    }
    return docx_bytes, stats
