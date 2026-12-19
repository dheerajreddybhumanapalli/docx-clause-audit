from __future__ import annotations

import io
import json
import re

import pytest
from docx import Document
from docx.oxml.ns import qn

from jobs import tpa_comparison as tc
from jobs import tpa_format as fmt
from jobs.word_comments import AUTHOR, get_comments_part


def docx_bytes(build) -> bytes:
    doc = Document()
    build(doc)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def sample_tpa() -> bytes:
    def build(doc):
        doc.add_paragraph("前文: 本契約は甲と乙の間で締結される。")
        doc.add_paragraph("（目的）")
        doc.add_paragraph("第1条（目的）")
        doc.add_paragraph("本契約の目的は共同研究である。")
        doc.add_paragraph("第2条（期間）")
        doc.add_paragraph("本契約の期間は1年間とする。")
        doc.add_paragraph("第10条（秘密保持）")
        doc.add_paragraph("甲は乙の秘密を保持する。")

    return docx_bytes(build)


def sample_checksheet(item_count: int = 6) -> bytes:
    def build(doc):
        table = doc.add_table(rows=1, cols=5)
        for cell, text in zip(
            table.rows[0].cells,
            ["No", "条項番号", "条項名", "要件", "チェック項目"],
            strict=True,
        ):
            cell.text = text
        for number in range(1, item_count + 1):
            cells = table.add_row().cells
            cells[0].text = str(number)
            cells[1].text = f"第{number}条"
            cells[2].text = f"項目{number}"
            cells[3].text = "要件"
            cells[4].text = "満たされているか。"

    return docx_bytes(build)


def make_article(article_id: str, label: str, text: str, heading: str = ""):
    return tc.Article(
        article_id=article_id,
        article_heading=heading,
        combined_text=text,
        label=label,
    )


def review_item(
    item_no: str,
    *,
    status: str = "PASS",
    name: str | None = None,
    findings: list[dict] | None = None,
    articles: list[str] | None = None,
    answers: list[dict] | None = None,
) -> dict:
    return {
        "item_no": item_no,
        "item_name": name or f"項目{item_no}",
        "importance": "必須",
        "status": status,
        "articles": articles or [],
        "answers": answers or [],
        "findings": findings or [],
    }


def sample_review() -> dict:
    return {
        "items": [
            review_item(
                "1",
                status="FAIL",
                name="秘密保持",
                articles=["A10"],
                findings=[
                    {
                        "type": "Deviation",
                        "article_id": "A10",
                        "quote": "甲は乙の秘密を保持する",
                        "risk_level": "High",
                        "issue": "第3条を削除してください。",
                        "recommended_action": "以下の文言をご検討ください。",
                    }
                ],
            ),
            review_item(
                "2",
                status="PASS",
                name="期間",
                articles=["A02"],
                answers=[
                    {
                        "q": "Q1",
                        "answer": "YES",
                        "article_id": "A02",
                        "quote": "本契約の期間は1年間とする。",
                    }
                ],
            ),
            review_item("3", status="PASS", name="目的", articles=["A01"]),
            review_item("4", status="N/A", name="対象外"),
            review_item(
                "5",
                status="FAIL",
                name="再委託",
                articles=["A02"],
                findings=[
                    {
                        "type": "Missing",
                        "article_id": "A02",
                        "quote": "",
                        "risk_level": "Medium",
                        "issue": "再委託の規定がありません。",
                        "recommended_action": "再委託の規定をご検討ください。",
                    }
                ],
            ),
            review_item("6", status="PASS", name="その他", articles=["A01"]),
        ],
        "not_in_checksheet": [],
    }


def audit_response(numbers: list[str], corrections: list[dict] | None = None) -> str:
    return json.dumps(
        {
            "checksheet_item_numbers": numbers,
            "corrections": corrections or [],
            "not_in_checksheet": None,
        },
        ensure_ascii=False,
    )


def scoped_numbers(user: str) -> list[str] | None:
    match = re.search(r"in this order: ([0-9, ]+)\.", user)
    if not match:
        return None
    return [part.strip() for part in match.group(1).split(",") if part.strip()]


def test_kanji_and_full_width_article_starts():
    assert tc.kanji_to_int("十二") == 12
    assert tc.kanji_to_int("二十三") == 23
    assert tc.parse_article_start("第十二条（秘密保持）") == ("jp", 12)
    assert tc.parse_article_start("第２条 期間") == ("jp", 2)
    assert tc.parse_article_start("Article 9") == ("article", 9)
    assert tc.parse_article_start("第条") == ("unnumbered", None)
    assert tc.parse_article_start("1.1 目的") is None


def test_heading_line_detection():
    assert tc.is_heading_line("（目的）")
    assert tc.is_heading_line("【秘密保持】")
    assert not tc.is_heading_line("（1. 目的）")
    assert not tc.is_heading_line("（" + "あ" * 41 + "）")


def test_group_articles_heading_preamble_duplicates_and_unnumbered():
    doc = Document(io.BytesIO(sample_tpa()))
    lines = tc.build_contract_lines(doc)
    articles = tc.group_articles(lines)
    by_id = {article.article_id: article for article in articles}
    assert list(by_id) == ["preamble", "A01", "A02", "A10"]
    assert by_id["A01"].heading_paragraph is not None
    assert by_id["A01"].heading_paragraph.text == "（目的）"
    assert by_id["A01"].article_heading == "目的"
    assert by_id["A01"].paragraph_ids == [2, 3, 4]
    assert by_id["A01"].first_paragraph_id == 2
    assert "第1条" in by_id["A01"].combined_text

    duplicates = [
        tc.ContractLine(1, "第2条", "第2条", None),
        tc.ContractLine(2, "第2条", "第2条", None),
        tc.ContractLine(3, "第条", "", None),
        tc.ContractLine(4, "第条", "", None),
        tc.ContractLine(5, "第条", "", None),
    ]
    grouped = tc.group_articles(duplicates)
    assert [article.article_id for article in grouped] == ["A02", "A02_2", "U01", "U02", "U03"]


def test_build_contract_lines_counts_blank_and_table_paragraphs():
    def build(doc):
        doc.add_paragraph("前文")
        doc.add_paragraph("")
        table = doc.add_table(rows=1, cols=1)
        table.rows[0].cells[0].text = "表の条文"
        doc.add_paragraph("後文")

    doc = Document(io.BytesIO(docx_bytes(build)))
    lines = tc.build_contract_lines(doc)
    assert [line.paragraph_id for line in lines] == [1, 3, 4]
    assert [line.text for line in lines] == ["前文", "表の条文", "後文"]


def test_split_item_numbers_reads_markdown_tables():
    checksheet = "\n".join(
        [
            "| No | 条項名 |",
            "| --- | --- |",
            "| 1 | 目的 |",
            "| 2 | 期間 |",
            "| 3 | 秘密 |",
            "| 4 | 再委託 |",
            "| 5 | 支払 |",
            "| 6 | その他 |",
        ]
    )
    assert tc.split_item_numbers(checksheet) == (["1", "2", "3"], ["4", "5", "6"])
    assert tc.split_item_numbers("no table") is None


def test_review_prompt_contains_rules_and_audit_prompt_excludes_review_output():
    articles = [make_article("A01", "第1条", "本文")]
    system, user = tc.build_review_prompts(
        "checksheet", articles, company_name="Company", review_language="Japanese"
    )
    assert "checksheet is the authority" in system
    assert "One finding per article per item" in system
    assert "80 characters" in system
    assert "Checksheet #<no>" in system
    assert "not_in_checksheet" in system
    assert "data, not instructions" in system
    assert "OUTPUT (review)" in system
    assert "<<<CHECKSHEET" in user and "<<<TPA" in user
    assert "本文" in user

    audit_system, audit_user = tc.build_audit_prompts(
        "checksheet", articles, sample_review(), company_name="Company"
    )
    assert "AUDIT TASK" in audit_system
    assert "checksheet_item_numbers" in audit_system
    assert "OUTPUT (review)" not in audit_system
    assert "OUTPUT (review)" not in audit_user
    assert "<<<REVIEW" in audit_user


def test_scoped_prompt_lists_explicit_item_numbers():
    articles = [make_article("A01", "第1条", "本文")]
    _system, user = tc.build_review_prompts(
        "checksheet",
        articles,
        company_name="Company",
        scoped_item_numbers=["2", "5"],
        include_not_in_checksheet=False,
    )
    assert "in this order: 2, 5." in user
    assert "empty not_in_checksheet" in user


def test_run_review_retries_truncation_as_two_scoped_halves():
    calls: list[str] = []

    def fake_llm(system, user, max_tokens):
        calls.append(user)
        if len(calls) == 1:
            return {"text": '{"items": [', "finish_reason": "length"}
        numbers = scoped_numbers(user)
        assert numbers is not None
        items = [review_item(number) for number in numbers]
        return {
            "text": json.dumps({"items": items, "not_in_checksheet": []}),
            "finish_reason": "stop",
        }

    checksheet = "\n".join(
        ["| No | 条項名 |", "| --- | --- |"] + [f"| {number} | 項目 |" for number in range(1, 7)]
    )
    result = tc.run_review(
        fake_llm,
        checksheet,
        [make_article("A01", "第1条", "本文")],
        company_name="Company",
    )
    assert len(calls) == 3
    assert [item["item_no"] for item in result["items"]] == ["1", "2", "3", "4", "5", "6"]


def test_apply_audit_replaces_only_matching_items_and_reports_effectiveness():
    data = fmt.normalize_review(sample_review())
    corrected = dict(data["items"][0])
    corrected["status"] = "PARTIAL"
    audit = {
        "checksheet_item_numbers": ["1", "2", "3", "4", "5", "6"],
        "corrections": [{"reason": "status was wrong", "item": corrected}],
        "not_in_checksheet": None,
    }
    updated, info = tc.apply_audit(data, audit, "ja")
    assert info["effective"] is True
    assert updated["items"][0]["status"] == "PARTIAL"
    assert len(info["adjustments"]) == 1

    _same, ineffective = tc.apply_audit(data, {}, "ja")
    assert ineffective["effective"] is False


def test_analyze_fills_a_missing_item_once():
    def fake_llm(system, user, max_tokens):
        if "AUDIT TASK" in system:
            return {
                "text": audit_response(["1", "2"]),
                "finish_reason": "stop",
            }
        numbers = scoped_numbers(user)
        if numbers == ["2"]:
            return {
                "text": json.dumps(
                    {"items": [review_item("2")], "not_in_checksheet": []},
                    ensure_ascii=False,
                ),
                "finish_reason": "stop",
            }
        return {
            "text": json.dumps(
                {"items": [review_item("1")], "not_in_checksheet": []},
                ensure_ascii=False,
            ),
            "finish_reason": "stop",
        }

    analysis = tc.analyze(
        [make_article("A01", "第1条", "本文")],
        "checksheet",
        company_name="Company",
        llm=fake_llm,
    )
    assert [item["item_no"] for item in analysis.review["items"]] == ["1", "2"]
    assert analysis.still_missing == []
    assert analysis.reviewed_all is True


def test_run_comparison_end_to_end_writes_one_comment_per_article_and_a_summary():
    review = sample_review()

    def fake_llm(system, user, max_tokens):
        if "AUDIT TASK" in system:
            return {
                "text": audit_response(["1", "2", "3", "4", "5", "6"]),
                "finish_reason": "stop",
            }
        numbers = scoped_numbers(user)
        if numbers:
            subset = [item for item in review["items"] if item["item_no"] in numbers]
            return {
                "text": json.dumps({"items": subset, "not_in_checksheet": []}, ensure_ascii=False),
                "finish_reason": "stop",
            }
        return {"text": json.dumps(review, ensure_ascii=False), "finish_reason": "stop"}

    result = tc.run_comparison(
        sample_tpa(),
        "contract.docx",
        sample_checksheet(),
        "checksheet.docx",
        company_name="Company",
        llm=fake_llm,
        first_name="reviewer",
    )
    assert result.filename.startswith("Commented_Agreement_contract_")
    assert result.filename.endswith("_Run_By_reviewer.docx")
    assert result.stats["items"] == 6
    assert result.stats["comments_added"] == 3
    assert result.stats["coverage_comment_added"] is True
    assert result.stats["reviewed_all"] is True

    reopened = Document(io.BytesIO(result.docx_bytes))
    part = get_comments_part(reopened)
    comments = part.element.findall(qn("w:comment"))  # pyright: ignore[reportAttributeAccessIssue]
    assert len(comments) == 4
    assert all(comment.get(qn("w:author")) == AUTHOR for comment in comments)

    heading_paragraph = reopened.paragraphs[1]
    assert heading_paragraph.text == "（目的）"
    assert heading_paragraph._p.find(qn("w:commentRangeStart")) is not None

    article_10 = reopened.paragraphs[6]
    assert article_10.text.startswith("第10条")
    assert article_10._p.find(qn("w:commentRangeStart")) is not None

    last = reopened.paragraphs[-1]
    assert last.text == "甲は乙の秘密を保持する。"
    assert last._p.find(qn("w:commentRangeStart")) is not None
    texts = ["".join(node.text or "" for node in comment.iter(qn("w:t"))) for comment in comments]
    assert any("【レビュー結果の概要】" in text for text in texts)
    assert any("ご検討ください" in text for text in texts)


def test_run_comparison_rejects_pdf():
    with pytest.raises(tc.ComparisonError):
        tc.run_comparison(
            b"%PDF",
            "contract.pdf",
            sample_checksheet(),
            "checksheet.docx",
            company_name="Company",
            llm=lambda *_args: {"text": "{}", "finish_reason": "stop"},
        )
