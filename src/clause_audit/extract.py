"""Read the 75-item checksheet out of the checksheet *document*.

In production the checksheet arrives as a PDF/DOCX from the audit team and is
read by Azure Document Intelligence (prebuilt-layout): the table structure is
recovered, cells come back with confidences, and the rows become the audit
instrument. This module keeps that shape:

* ``azure``   — the production path, used when ``DOCINTEL_ENDPOINT`` and
  ``DOCINTEL_KEY`` are set. Not exercised in CI (no credentials).
* ``offline`` — parses the same table straight out of the ``.docx`` with
  python-docx. This is what CI and the demo run, and it is the reason the repo
  is runnable without a cloud subscription.

Both backends return the same :class:`ExtractionResult`, and both validate the
rows: a malformed row is rejected, not silently coerced.
"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document

ID_PATTERN = re.compile(r"^CS-\d{3}$")
ARTICLE_PATTERN = re.compile(r"^第(?P<number>\d+)条\s*(?:[（(]\s*(?P<heading>[^）)]*?)\s*[）)])?$")
SEVERITIES = {"高", "中", "低"}

# Column headers drift between audit teams; match on intent, not exact wording.
HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "id": ("項番", "番号", "no", "id", "項番号"),
    "article": ("条項", "条項番号", "条番号", "参照条項"),
    "category": ("カテゴリ", "分類", "区分", "カテゴリー"),
    "requirement": ("要求事項", "要求", "チェック内容", "確認事項"),
    "severity": ("重要度", "リスク", "重大性"),
}


class ExtractionError(RuntimeError):
    """The checksheet could not be read as a 75-item instrument."""


@dataclass(frozen=True)
class ChecksheetItem:
    id: str
    article: str
    article_number: int
    heading: str
    category: str
    severity: str
    requirement: str
    evidence_hint: str = ""
    source_confidence: float = 1.0


@dataclass
class ExtractionResult:
    items: list[ChecksheetItem]
    backend: str
    source: str
    warnings: list[str] = field(default_factory=list)

    def by_id(self, item_id: str) -> ChecksheetItem | None:
        for item in self.items:
            if item.id == item_id:
                return item
        return None


def _clean(text: str) -> str:
    """Collapse whitespace, keep character width: this text may be displayed."""
    return re.sub(r"[\s\u3000]+", " ", text or "").strip()


def _fold(text: str) -> str:
    """NFKC-fold for parsing: full-width digits, parentheses, brackets."""
    return unicodedata.normalize("NFKC", _clean(text))


def _parse_article(raw: str, row_id: str) -> tuple[str, int, str]:
    cleaned = _clean(raw)
    match = ARTICLE_PATTERN.match(_fold(raw))
    if not match:
        raise ExtractionError(f"{row_id}: 条項を解釈できない: {raw!r}")
    heading = (match.group("heading") or "").strip()
    return cleaned, int(match.group("number")), heading


def _build_item(values: dict[str, str], row_id: str, confidence: float) -> ChecksheetItem:
    item_id = _fold(values.get("id", ""))
    if not ID_PATTERN.match(item_id):
        raise ExtractionError(f"項番が CS-nnn 形式でない: {values.get('id')!r}")
    severity = _fold(values.get("severity", ""))
    if severity not in SEVERITIES:
        raise ExtractionError(f"{item_id}: 重要度が不正: {severity!r}")
    requirement = _clean(values.get("requirement", ""))
    if len(requirement) < 4:
        raise ExtractionError(f"{item_id}: 要求事項が空")
    article, number, heading = _parse_article(values.get("article", ""), item_id)
    return ChecksheetItem(
        id=item_id,
        article=article,
        article_number=number,
        heading=heading,
        category=_clean(values.get("category", "")),
        severity=severity,
        requirement=requirement,
        evidence_hint=_clean(values.get("evidence_hint", "")),
        source_confidence=confidence,
    )


def _map_headers(header_cells: list[str]) -> dict[int, str]:
    mapping: dict[int, str] = {}
    for index, cell in enumerate(header_cells):
        cleaned = _fold(cell).lower()
        for field_name, aliases in HEADER_ALIASES.items():
            if field_name in mapping.values():
                continue
            if any(alias.lower() == cleaned or alias.lower() in cleaned for alias in aliases):
                mapping[index] = field_name
                break
    missing = {"id", "article", "category", "requirement", "severity"} - set(mapping.values())
    if missing:
        raise ExtractionError(f"必須列が見つからない: {sorted(missing)}")
    return mapping


def _extract_offline(path: Path) -> ExtractionResult:
    if path.suffix.lower() != ".docx":
        raise ExtractionError(
            f"offline バックエンドは .docx のみ対応（{path.suffix}）。"
            "PDF は azure バックエンドを使う。"
        )

    document = Document(str(path))
    if not document.tables:
        raise ExtractionError(f"{path.name}: 表が見つからない")

    table = next((t for t in document.tables if _looks_like_checksheet(t)), document.tables[0])
    rows = [[_clean(cell.text) for cell in row.cells] for row in table.rows]
    if not rows:
        raise ExtractionError(f"{path.name}: 表が空")

    mapping = _map_headers(rows[0])
    items: list[ChecksheetItem] = []
    warnings: list[str] = []

    for row in rows[1:]:
        if not any(row):
            continue
        values = {
            field_name: row[index] if index < len(row) else ""
            for index, field_name in mapping.items()
        }
        try:
            items.append(_build_item(values, row_id=values.get("id", "<no id>"), confidence=1.0))
        except ExtractionError as exc:
            warnings.append(str(exc))

    if not items:
        raise ExtractionError(f"{path.name}: 項目を 1 件も抽出できなかった")
    return ExtractionResult(items=items, backend="offline", source=str(path), warnings=warnings)


def _looks_like_checksheet(table) -> bool:
    try:
        header = [_clean(cell.text) for cell in table.rows[0].cells]
        _map_headers(header)
        return True
    except (ExtractionError, IndexError):
        return False


def _extract_azure(path: Path) -> ExtractionResult:
    """Production path: prebuilt-layout, tables and cell confidences."""
    try:
        from azure.ai.documentintelligence import (  # noqa: PLC0415  # type: ignore[import-not-found]
            DocumentIntelligenceClient,
        )
        from azure.core.credentials import (  # noqa: PLC0415  # type: ignore[import-not-found]
            AzureKeyCredential,
        )
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise ExtractionError(
            "azure バックエンドには azure-ai-documentintelligence が必要。"
            "`pip install azure-ai-documentintelligence` を実行するか、--backend offline を使う。"
        ) from exc

    endpoint = os.environ.get("DOCINTEL_ENDPOINT")
    key = os.environ.get("DOCINTEL_KEY")
    if not endpoint or not key:
        raise ExtractionError("DOCINTEL_ENDPOINT / DOCINTEL_KEY が未設定")

    client = DocumentIntelligenceClient(endpoint=endpoint, credential=AzureKeyCredential(key))
    with path.open("rb") as handle:
        poller = client.begin_analyze_document("prebuilt-layout", body=handle)
    result = poller.result()

    items: list[ChecksheetItem] = []
    warnings: list[str] = []
    for table in result.tables or []:
        grid: dict[int, dict[int, tuple[str, float]]] = {}
        for cell in table.cells:
            confidence = float(getattr(cell, "confidence", 1.0) or 1.0)
            grid.setdefault(cell.row_index, {})[cell.column_index] = (
                _clean(cell.content),
                confidence,
            )

        if 0 not in grid:
            continue
        header = [grid[0][i][0] for i in sorted(grid[0])]
        try:
            mapping = _map_headers(header)
        except ExtractionError:
            continue

        for row_index in sorted(grid):
            if row_index == 0:
                continue
            row = grid[row_index]
            values = {field_name: row[i][0] for i, field_name in mapping.items() if i in row}
            confidence = min((row[i][1] for i in mapping if i in row), default=1.0)
            try:
                items.append(
                    _build_item(
                        values,
                        row_id=values.get("id", "<no id>"),
                        confidence=confidence,
                    )
                )
            except ExtractionError as exc:
                warnings.append(str(exc))

    if not items:
        raise ExtractionError(f"{path.name}: Document Intelligence が表を返さなかった")
    return ExtractionResult(items=items, backend="azure", source=str(path), warnings=warnings)


def extract_checksheet(path: str | Path, backend: str = "auto") -> ExtractionResult:
    """Read the checksheet document into items.

    ``backend`` is ``auto`` (azure when credentials are present, otherwise
    offline), ``offline`` or ``azure``.
    """
    path = Path(path)
    if not path.exists():
        raise ExtractionError(f"チェックシートが見つからない: {path}")

    if backend == "auto":
        backend = "azure" if os.environ.get("DOCINTEL_ENDPOINT") else "offline"
    if backend == "offline":
        return _extract_offline(path)
    if backend == "azure":
        return _extract_azure(path)
    raise ExtractionError(f"未知のバックエンド: {backend}")
