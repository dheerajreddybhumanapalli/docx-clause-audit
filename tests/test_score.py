from __future__ import annotations

import json
from pathlib import Path

import pytest

from clause_audit.docmodel import parse_document
from clause_audit.extract import ChecksheetItem, extract_checksheet
from clause_audit.inject import inject_comments
from clause_audit.review import COMPLIANT, review_document
from clause_audit.score import (
    aggregate,
    anchor_is_right,
    heading_token,
    load_expected,
    load_headings,
    read_verdicts,
    render,
    score_directory,
    score_document,
    to_json,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.fixture(scope="module")
def items() -> list[ChecksheetItem]:
    return extract_checksheet(FIXTURES / "checksheet-75.docx").items


@pytest.fixture(scope="module")
def expected() -> dict[str, dict[str, str]]:
    return load_expected(FIXTURES / "expected-findings.yaml")


@pytest.fixture(scope="module")
def reviewed(tmp_path_factory, items) -> Path:
    out = tmp_path_factory.mktemp("reviewed")
    for name in ("tpa-01", "tpa-02", "tpa-03"):
        source = FIXTURES / f"{name}.docx"
        findings = review_document(parse_document(source), items).findings
        inject_comments(source, findings, out / f"{name}.reviewed.docx")
    return out


def test_verdicts_are_read_back_from_the_document(reviewed) -> None:
    verdicts = read_verdicts(reviewed / "tpa-01.reviewed.docx")
    assert len(verdicts) == 11
    assert verdicts["CS-019"] == "altered"
    assert verdicts["CS-055"] == "missing"
    assert verdicts["CS-046"] == "contradictory"


def test_uncommented_items_read_as_compliant(reviewed, expected) -> None:
    report = score_document(reviewed / "tpa-01.reviewed.docx", expected["tpa-01"])
    assert report.total == 75
    assert report.commented == 11
    assert report.correct == 73


def test_every_planted_defect_is_found(reviewed, expected) -> None:
    report = aggregate(score_directory(reviewed, expected))
    counts = report.defect_counts
    assert counts == {"flagged": 30, "real": 23, "hit": 23}
    assert report.defect_recall == 1.0


def test_accuracy_is_what_the_readme_claims(reviewed, expected) -> None:
    report = aggregate(score_directory(reviewed, expected))
    assert (report.correct, report.total) == (218, 225)
    assert f"{report.accuracy:.1%}" == "96.9%"


def test_misses_are_listed_with_both_sides(reviewed, expected) -> None:
    report = aggregate(score_directory(reviewed, expected))
    assert len(report.misses) == 7
    assert all(m.expected == COMPLIANT and m.actual == "altered" for m in report.misses)


def test_comments_land_on_the_clause_they_concern(reviewed, expected) -> None:
    headings = load_headings(FIXTURES / "checksheet-75.docx")
    report = aggregate(score_directory(reviewed, expected, headings))
    assert report.anchor_total == 24
    assert report.anchored == report.anchor_total


def test_heading_token_survives_renumbering() -> None:
    assert heading_token("第19条（引継ぎ）") == "引継ぎ"
    assert anchor_is_right("altered", "第19条（引継ぎ）", "第18条（業務の引継ぎ）", "")
    assert not anchor_is_right("altered", "第19条（引継ぎ）", "第3条（業務の範囲）", "")


def test_contradiction_may_anchor_on_the_offending_clause() -> None:
    assert anchor_is_right(
        "contradictory",
        "第13条（帳簿）",
        "第18条（業務の引継ぎ）",
        "第13条（帳簿及び記録の保存）は…第18条（業務の引継ぎ）は…",
    )


def test_missing_documents_are_skipped(reviewed, expected) -> None:
    reports = score_directory(reviewed / "nope", expected)
    assert reports == []


def test_report_renders_for_a_human(reviewed, expected) -> None:
    text = render(aggregate(score_directory(reviewed, expected)))
    assert "accuracy 218/225 = 96.9%" in text
    assert "defect precision 76.7% recall 100.0%" in text
    assert "compliant      -> altered          7   <-- miss" in text


def test_json_is_machine_readable(reviewed, expected) -> None:
    payload = json.loads(to_json(score_directory(reviewed, expected)))
    assert len(payload["documents"]) == 3
    assert payload["documents"][0]["total"] == 75
    assert sum(d["correct"] for d in payload["documents"]) == 218
