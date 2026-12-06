from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document

from clause_audit.docmodel import parse_document
from clause_audit.extract import ChecksheetItem, extract_checksheet
from clause_audit.inject import (
    DEFAULT_AUTHOR,
    DEFAULT_INITIALS,
    comment_text,
    inject_comments,
)
from clause_audit.review import ALTERED, COMPLIANT, review_document

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.fixture(scope="module")
def items() -> list[ChecksheetItem]:
    return extract_checksheet(FIXTURES / "checksheet-75.docx").items


@pytest.fixture(scope="module")
def findings(items):
    return review_document(parse_document(FIXTURES / "tpa-01.docx"), items).findings


@pytest.fixture(scope="module")
def reviewed(tmp_path_factory, findings) -> Path:
    out = tmp_path_factory.mktemp("out") / "tpa-01.reviewed.docx"
    inject_comments(FIXTURES / "tpa-01.docx", findings, out)
    return out


def test_every_defect_gets_a_comment(reviewed, findings) -> None:
    document = Document(str(reviewed))
    comments = list(document.comments)
    defects = [f for f in findings if f.is_defect]
    assert len(comments) == len(defects) == 11


def test_compliant_items_are_left_alone(reviewed, findings) -> None:
    compliant = {f.item_id for f in findings if f.verdict == COMPLIANT}
    assert compliant
    text = "\n".join(c.text for c in Document(str(reviewed)).comments)
    assert not any(item_id in text for item_id in compliant)


def test_comment_carries_the_item_id_and_requirement(reviewed, findings) -> None:
    comments = {c.text.split("｜")[0]: c.text for c in Document(str(reviewed)).comments}
    finding = next(f for f in findings if f.item_id == "CS-019")
    body = comments["CS-019"]
    assert body.startswith("CS-019｜改変｜重要度")
    assert finding.requirement in body
    assert finding.reason in body


def test_body_text_is_unchanged(reviewed) -> None:
    before = [p.text for p in Document(str(FIXTURES / "tpa-01.docx")).paragraphs]
    after = [p.text for p in Document(str(reviewed)).paragraphs]
    assert before == after


def test_comment_anchors_to_the_quoted_sentence(reviewed) -> None:
    document = Document(str(reviewed))
    hits = [p for p in document.paragraphs if "翌々月末日" in p.text]
    assert len(hits) == 1
    assert "commentRangeStart" in hits[0]._p.xml
    assert "commentRangeEnd" in hits[0]._p.xml


def test_missing_clause_anchors_on_the_following_heading(reviewed) -> None:
    document = Document(str(reviewed))
    heading = next(p for p in document.paragraphs if p.text.startswith("第17条"))
    assert "commentRangeStart" in heading._p.xml


def test_author_and_initials_are_recorded(reviewed) -> None:
    comments = list(Document(str(reviewed)).comments)
    assert {c.author for c in comments} == {DEFAULT_AUTHOR}
    assert {c.initials for c in comments} == {DEFAULT_INITIALS}


def test_reinjection_skips_what_is_already_there(reviewed, findings, tmp_path) -> None:
    again = tmp_path / "again.docx"
    report = inject_comments(reviewed, findings, again)
    assert report.injected == 0
    assert len(report.skipped) == 11
    assert len(list(Document(str(again)).comments)) == 11


def test_output_directory_is_created(findings, tmp_path) -> None:
    out = tmp_path / "nested" / "dir" / "tpa-01.docx"
    inject_comments(FIXTURES / "tpa-01.docx", findings, out)
    assert out.exists()


def test_report_counts_by_verdict(findings, tmp_path) -> None:
    report = inject_comments(FIXTURES / "tpa-01.docx", findings, tmp_path / "r.docx")
    assert report.by_verdict == {"altered": 7, "missing": 3, "contradictory": 1}
    assert report.anchored["CS-055"].startswith("第17条")


def test_comment_text_is_readable_in_japanese(items, findings) -> None:
    finding = next(f for f in findings if f.item_id == "CS-046")
    body = comment_text(finding)
    lines = body.split("\n")
    assert lines[0].endswith("｜業務の引継ぎ") or "重要度" in lines[0]
    assert any(line.startswith("要求水準: ") for line in lines)
    assert any(line.startswith("所見: ") for line in lines)


def test_altered_finding_quotes_the_deviation(findings) -> None:
    finding = next(f for f in findings if f.item_id == "CS-019" and f.verdict == ALTERED)
    assert "翌々月末日" in comment_text(finding)
