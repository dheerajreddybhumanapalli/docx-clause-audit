from __future__ import annotations

import io
import json
from datetime import datetime

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

from jobs import checksheet_generation as cg


def row(clause_number="第2条", term="秘密保持", requirement="開示を禁止する。", questions=None):
    return {
        "clause_number": clause_number,
        "clause_title": "秘密保持",
        "contract_term": term,
        "requirement": requirement,
        "checklist_questions": questions if questions is not None else ["開示が禁止されているか。"],
        "pass_criteria": "禁止条項があること。",
        "source_excerpt": "受領者は秘密情報を開示してはならない。",
        "criticality": "必須",
    }


def test_split_chunks_keeps_articles():
    text = "前文です。\n第1条（目的）\n目的条文。\n第2条（期間）\n期間条文。"
    chunks = cg.split_chunks(text)
    assert len(chunks) == 2
    assert "前文" in chunks[0] and "第1条" in chunks[0]
    assert chunks[1].startswith("第2条")


def test_split_chunks_ignores_empty_text():
    assert cg.split_chunks("   ") == []


def test_long_article_is_windowed_with_overlap():
    text = "第1条 " + "あ" * 246
    chunks = cg.split_chunks(text, chunk_size=100, overlap=20)
    assert [len(chunk) for chunk in chunks] == [100, 100, 90]
    assert chunks[0][-20:] == chunks[1][:20]
    assert chunks[1][-20:] == chunks[2][:20]


def test_overlap_must_be_smaller_than_chunk():
    with pytest.raises(ValueError):
        cg.split_chunks("第1条 本文", chunk_size=10, overlap=10)


def test_system_prompt_has_the_required_japanese_rules():
    prompt = cg.build_system_prompt("Acme")
    assert "Acme" in prompt
    assert "臨床試験" in prompt
    assert "推測" in prompt and "創作" in prompt
    assert "〜されているか。" in prompt
    assert "source_excerpt" in prompt
    assert "criticality" in prompt
    assert "マークダウン" in prompt


def test_user_prompt_contains_chunk_example_and_self_check():
    prompt = cg.build_user_prompt("第1条の本文です。")
    assert "第1条の本文です。" in prompt
    assert "出力例" in prompt
    assert "自己確認" in prompt
    assert "有効なJSON" in prompt


def test_parse_json_rows_accepts_array_object_and_fences():
    array = json.dumps([row()], ensure_ascii=False)
    assert cg.parse_json_rows(array)[0]["clause_number"] == "第2条"
    wrapped = json.dumps({"checklist": [row()]}, ensure_ascii=False)
    assert len(cg.parse_json_rows(wrapped)) == 1
    fenced = f"```json\n{array}\n```"
    assert len(cg.parse_json_rows(fenced)) == 1
    prose = f"Here is the result:\n{array}\nDone."
    assert len(cg.parse_json_rows(prose)) == 1


def test_parse_json_rows_rejects_unusable_replies():
    with pytest.raises(ValueError):
        cg.parse_json_rows("")
    with pytest.raises(ValueError):
        cg.parse_json_rows("not json")
    with pytest.raises(ValueError):
        cg.parse_json_rows('{"other": 1}')


def test_normalize_row_adds_id_chunk_and_defaults():
    normalized = cg.normalize_row({"clause_number": " 第3条 "}, 7)
    assert normalized["clause_number"] == "第3条"
    assert normalized["chunk_id"] == 7
    assert len(normalized["id"]) == 36
    assert normalized["checklist_questions"] == []


def test_extract_chunk_retries_a_failing_call():
    replies = iter([RuntimeError("boom1"), RuntimeError("boom2"), json.dumps([row()])])
    sleeps = []

    def fake_llm(_system, _user, _max_tokens):
        result = next(replies)
        if isinstance(result, Exception):
            raise result
        return result

    rows, failed = cg.extract_chunk(
        "第2条 本文", 1, company_name="Company", call_llm=fake_llm, sleep=sleeps.append
    )
    assert not failed
    assert len(rows) == 1
    assert sleeps == [cg.RETRY_PAUSE, cg.RETRY_PAUSE]


def test_extract_chunk_gives_up_after_all_retries():
    calls = []

    def broken(_system, _user, _max_tokens):
        calls.append(1)
        raise RuntimeError("down")

    rows, failed = cg.extract_chunk(
        "第1条", 2, company_name="Company", call_llm=broken, sleep=lambda _s: None
    )
    assert rows == [] and failed
    assert len(calls) == cg.MAX_RETRIES


def test_extract_chunk_invalid_json_returns_empty_not_failed():
    rows, failed = cg.extract_chunk(
        "第1条", 1, company_name="Company", call_llm=lambda *_: "oops", sleep=lambda _s: None
    )
    assert rows == [] and not failed


def test_dedupe_normalizes_whitespace_case_and_question_order():
    first = cg.normalize_row(
        row(requirement="前受領者は 開示する。", questions=["Aか。", "Bか。"]), 1
    )
    duplicate = cg.normalize_row(
        row(requirement=" 前受領者は   開示する。", questions=["Bか。", "Aか。"]), 2
    )
    assert duplicate["chunk_id"] == 2
    different = cg.normalize_row(row(requirement="別の要件。"), 2)
    kept = cg.dedupe_rows([first, duplicate, different])
    assert len(kept) == 2
    assert kept[0]["requirement"].strip().startswith("前受領者")
    assert kept[1]["requirement"] == "別の要件。"


def test_natural_sort_puts_article_2_before_article_10():
    rows = [
        {"clause_number": "第10条", "contract_term": "b", "requirement": "r"},
        {"clause_number": "第2条", "contract_term": "a", "requirement": "r"},
        {"clause_number": "第1条", "contract_term": "c", "requirement": "r"},
        {"clause_number": "第2条", "contract_term": "b", "requirement": "r"},
    ]
    ordered = [r["clause_number"] + r["contract_term"] for r in cg.sort_rows(rows)]
    assert ordered == ["第1条c", "第2条a", "第2条b", "第10条b"]


def test_natural_sort_handles_full_width_digits_and_empty():
    assert cg.natural_key("第２条") == cg.natural_key("第2条")
    rows = [
        {"clause_number": "", "contract_term": "z", "requirement": "r"},
        {"clause_number": "第2条", "contract_term": "a", "requirement": "r"},
    ]
    ordered = cg.sort_rows(rows)
    assert ordered[0]["clause_number"] == "第2条"
    assert ordered[-1]["clause_number"] == ""


def test_stable_sort_keeps_document_order_for_equal_keys():
    rows = [
        {"clause_number": "第1条", "contract_term": "a", "requirement": "first", "chunk_id": 1},
        {"clause_number": "第1条", "contract_term": "a", "requirement": "first", "chunk_id": 2},
    ]
    assert [r["chunk_id"] for r in cg.sort_rows(rows)] == [1, 2]


def test_output_filename_sanitises_and_timestamps():
    name = cg.output_filename("My Template #1.docx", "Taro", when=datetime(2026, 1, 2, 3, 4, 5))
    assert name.startswith("Playbook_Checksheet_My_Template")
    assert "20260102_030405_run_by_Taro" in name
    assert name.endswith(".docx")
    assert " " not in name and "#" not in name


def test_output_filename_handles_japanese_names():
    name = cg.output_filename("契約テンプレート.docx", "太郎")
    assert name.startswith("Playbook_Checksheet_契約テンプレート_")
    assert name.endswith("_run_by_太郎.docx")


def test_write_checksheet_docx_has_headers_matching_columns():
    rows = [
        cg.normalize_row(row(clause_number="第2条", questions=["質問1か。", "質問2か。"]), 1),
        cg.normalize_row(row(clause_number="第10条", requirement="別の要件。"), 1),
    ]
    data = cg.write_checksheet_docx(rows, "Company")
    doc = Document(io.BytesIO(data))

    assert doc.paragraphs[0].text == "Company Contract Compliance Checksheet"
    assert doc.paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert doc.paragraphs[1].text == "Total Checklist Items : 2"

    table = doc.tables[0]
    assert table.style.name == "Table Grid"
    assert len(table.columns) == 9
    assert [cell.text for cell in table.rows[0].cells] == cg.HEADERS
    assert len(table.rows) == 3

    first = table.rows[1].cells
    assert first[0].text == "1"
    assert first[1].text == "第2条"
    assert "Q1: 質問1か。" in first[5].text
    assert "Q2: 質問2か。" in first[5].text
    assert first[7].text == "☐ PASS ☐ FAIL ☐ PARTIAL"
    assert first[8].text == ""
    assert "根拠:" in first[4].text

    # East-Asian font is set on runs so Japanese renders in the same typeface.
    run = first[1].paragraphs[0].runs[0]
    rfonts = run._element.rPr.find(qn("w:rFonts"))
    assert rfonts.get(qn("w:eastAsia")) == "Yu Gothic"
    assert run.font.name == "Calibri"


def test_write_checksheet_docx_handles_rows_without_questions():
    data = cg.write_checksheet_docx([cg.normalize_row(row(), 1)], "Company")
    doc = Document(io.BytesIO(data))
    assert "Q1:" in doc.tables[0].rows[1].cells[5].text


def test_generate_checksheet_end_to_end():
    source = Document()
    source.add_paragraph("第1条（目的）")
    source.add_paragraph("本契約の目的は臨床試験の実施とする。")
    source.add_paragraph("第2条（秘密保持）")
    source.add_paragraph("受領者は秘密情報を第三者に開示してはならない。")
    buffer = io.BytesIO()
    source.save(buffer)

    def fake_llm(_system, user_prompt, _max_tokens):
        if "第1条" in user_prompt:
            return json.dumps(
                [
                    row(clause_number="第1条", term="目的", requirement="目的を定める。"),
                    row(clause_number="第1条", term="目的", requirement="目的を定める。"),
                ],
                ensure_ascii=False,
            )
        return json.dumps(
            [row(clause_number="第2条", term="秘密保持", requirement="開示を禁止する。")],
            ensure_ascii=False,
        )

    data, stats = cg.generate_checksheet(
        buffer.getvalue(),
        "template.docx",
        company_name="Company",
        call_llm=fake_llm,
        sleep=lambda _s: None,
    )
    assert stats == {
        "chunks": 2,
        "extracted_rows": 3,
        "rows": 2,
        "failed_chunks": [],
    }
    doc = Document(io.BytesIO(data))
    table = doc.tables[0]
    assert len(table.rows) == 3
    assert table.rows[1].cells[1].text == "第1条"
    assert table.rows[2].cells[1].text == "第2条"


def test_generate_checksheet_records_failed_chunks_and_continues():
    source = Document()
    source.add_paragraph("第1条（目的）")
    source.add_paragraph("目的条文。")
    buffer = io.BytesIO()
    source.save(buffer)

    data, stats = cg.generate_checksheet(
        buffer.getvalue(),
        "template.docx",
        company_name="Company",
        call_llm=lambda *_: (_ for _ in ()).throw(RuntimeError("down")),
        sleep=lambda _s: None,
    )
    assert stats["failed_chunks"] == [1]
    assert stats["rows"] == 0
    assert Document(io.BytesIO(data)).paragraphs[1].text == "Total Checklist Items : 0"
