from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from docx import Document

from clause_audit.extract import ExtractionError, extract_checksheet

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"


@pytest.fixture(scope="module")
def result():
    return extract_checksheet(FIXTURES / "checksheet-75.docx", backend="offline")


def test_all_75_items_are_recovered(result) -> None:
    assert len(result.items) == 75
    assert result.backend == "offline"
    assert not result.warnings


def test_ids_are_sequential_and_unique(result) -> None:
    ids = [item.id for item in result.items]
    assert ids == [f"CS-{n:03d}" for n in range(1, 76)]


def test_fields_are_validated_not_coerced(result) -> None:
    for item in result.items:
        assert item.severity in {"高", "中", "低"}
        assert item.article_number >= 1
        assert item.requirement
        assert item.category


def test_extraction_matches_the_authored_source(result) -> None:
    """Fidelity check: the document round-trips the authored instrument."""
    source = yaml.safe_load(
        (FIXTURES / "source" / "checksheet-75.yaml").read_text(encoding="utf-8")
    )
    expected = {row["id"]: row for row in source["items"]}
    assert set(expected) == {item.id for item in result.items}

    for item in result.items:
        row = expected[item.id]
        assert item.article_number == int(row["article"].removeprefix("第").removesuffix("条"))
        assert item.heading == row["heading"]
        assert item.category == row["category"]
        assert item.severity == row["severity"]
        assert item.requirement == row["requirement"]


def test_heading_is_split_from_the_article_column(result) -> None:
    item = result.by_id("CS-015")
    assert item is not None
    assert item.article == "第5条（再委託）"
    assert item.heading == "再委託"


def test_missing_column_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "broken.docx"
    document = Document()
    table = document.add_table(rows=2, cols=4)
    for cell, text in zip(
        table.rows[0].cells, ["項番", "条項", "カテゴリ", "要求事項"], strict=True
    ):
        cell.text = text
    for cell, text in zip(
        table.rows[1].cells, ["CS-001", "第1条（目的）", "目的", "何か"], strict=True
    ):
        cell.text = text
    document.save(str(path))

    with pytest.raises(ExtractionError, match="必須列"):
        extract_checksheet(path, backend="offline")


def test_bad_severity_is_reported_not_swallowed(tmp_path: Path) -> None:
    path = tmp_path / "severity.docx"
    document = Document()
    table = document.add_table(rows=2, cols=5)
    for cell, text in zip(
        table.rows[0].cells, ["項番", "条項", "カテゴリ", "要求事項", "重要度"], strict=True
    ):
        cell.text = text
    for cell, text in zip(
        table.rows[1].cells,
        ["CS-001", "第1条（目的）", "目的", "目的が特定されていること", "最高"],
        strict=True,
    ):
        cell.text = text
    document.save(str(path))

    with pytest.raises(ExtractionError, match="項目を 1 件も抽出できなかった"):
        extract_checksheet(path, backend="offline")


def test_pdf_is_refused_by_the_offline_backend(tmp_path: Path) -> None:
    path = tmp_path / "checksheet.pdf"
    path.write_bytes(b"%PDF-1.4 not really")
    with pytest.raises(ExtractionError, match="azure"):
        extract_checksheet(path, backend="offline")
