from __future__ import annotations

import io
import zipfile

import pytest
from docx import Document
from docx.enum.text import WD_BREAK
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from jobs.word_comments import (
    AUTHOR,
    CommentError,
    add_comment_to_full_paragraph,
    add_comment_to_matched_text,
    add_comment_to_runs,
    get_comments_part,
    next_comment_id,
    verify_created_comments,
)


def save_and_reopen(doc) -> Document:
    buffer = io.BytesIO()
    doc.save(buffer)
    buffer.seek(0)
    return Document(buffer)


def paragraphs_with_runs(*chunks: str):
    doc = Document()
    paragraph = doc.add_paragraph()
    for chunk in chunks:
        paragraph.add_run(chunk)
    return doc, paragraph


def comment_texts(doc) -> list[tuple[int, str, str]]:
    part = get_comments_part(doc)
    result = []
    for comment in part.element.findall(qn("w:comment")):
        text = "\n".join(
            "".join(t.text or "" for t in p.iter(qn("w:t"))) for p in comment.findall(qn("w:p"))
        )
        result.append((int(comment.get(qn("w:id"))), comment.get(qn("w:author")), text))
    return result


def test_creates_comments_part_when_absent_and_round_trips():
    doc, paragraph = paragraphs_with_runs("第1条", "（目的）")
    comment_id = add_comment_to_runs(doc, paragraph.runs, "1. 相違\n指摘：テスト")
    assert comment_id == 0
    verify_created_comments(doc)

    buffer = io.BytesIO()
    doc.save(buffer)
    with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
        names = archive.namelist()
        assert "word/comments.xml" in names
        content_types = archive.read("[Content_Types].xml").decode()
        assert "wordprocessingml.comments+xml" in content_types
        comments_xml = archive.read("word/comments.xml").decode()
        assert 'w:author="AI Review"' in comments_xml
        assert "1. 相違" in comments_xml
        assert "指摘：テスト" in comments_xml

    reopened = Document(io.BytesIO(buffer.getvalue()))
    assert comment_texts(reopened) == [(0, AUTHOR, "1. 相違\n指摘：テスト")]


def test_existing_human_comments_are_untouched_and_ids_continue():
    doc, paragraph = paragraphs_with_runs("本文")
    part = get_comments_part(doc)
    human = parse_xml(
        f'<w:comment {nsdecls("w")} w:id="5" w:author="Human Reviewer" w:initials="HR">'
        "<w:p><w:r><w:t>既存のコメント</w:t></w:r></w:p></w:comment>"
    )
    part.element.append(human)
    assert next_comment_id(doc) == 6

    new_id = add_comment_to_runs(doc, paragraph.runs, "新しい指摘")
    assert new_id == 6
    reopened = save_and_reopen(doc)
    comments = comment_texts(reopened)
    assert (5, "Human Reviewer", "既存のコメント") in comments
    assert (6, AUTHOR, "新しい指摘") in comments


def test_range_elements_are_siblings_of_runs():
    doc, paragraph = paragraphs_with_runs("第1条", "本文")
    add_comment_to_runs(doc, paragraph.runs, "指摘")
    children = list(paragraph._p.iterchildren())
    tags = [child.tag for child in children]
    start = tags.index(qn("w:commentRangeStart"))
    end = tags.index(qn("w:commentRangeEnd"))
    run_positions = [index for index, tag in enumerate(tags) if tag == qn("w:r")]
    between = [index for index in run_positions if start < index < end]
    assert between == run_positions[:2]
    assert between[0] == start + 1
    assert between[-1] == end - 1
    reference_run = children[end + 1]
    assert reference_run.tag == qn("w:r")
    assert reference_run.find(qn("w:commentReference")) is not None


def test_anchor_on_label_split_across_runs():
    doc, paragraph = paragraphs_with_runs("前文", "第２条", "（再委託）", "本文")
    add_comment_to_matched_text(doc, paragraph, "第2条", "指摘")
    children = list(paragraph._p.iterchildren())
    tags = [child.tag for child in children]
    start = tags.index(qn("w:commentRangeStart"))
    end = tags.index(qn("w:commentRangeEnd"))
    # Only the run containing 第２条 is between the range markers.
    start_run = tags.index(qn("w:r"), start)
    end_run = tags.index(qn("w:r"), start_run + 1)  # the next run after the label
    assert end < end_run
    assert "".join(t.text or "" for t in children[start_run].iter(qn("w:t"))) == "第２条"


def test_matched_text_spanning_several_runs():
    doc, paragraph = paragraphs_with_runs("甲は乙に再", "委託することが", "できる。")
    assert add_comment_to_matched_text(doc, paragraph, "再委託", "指摘")
    children = list(paragraph._p.iterchildren())
    tags = [child.tag for child in children]
    start = tags.index(qn("w:commentRangeStart"))
    end = tags.index(qn("w:commentRangeEnd"))
    covered = [index for index in range(start + 1, end) if tags[index] == qn("w:r")]
    assert len(covered) == 2


def test_matched_text_normalises_whitespace():
    doc, paragraph = paragraphs_with_runs("第 1 条", " 甲は乙に支払う。")
    assert add_comment_to_matched_text(doc, paragraph, "第1条", "指摘")
    comments = comment_texts(doc)
    assert len(comments) == 1
    # Anchored to the first run rather than falling back to the whole paragraph.
    children = list(paragraph._p.iterchildren())
    tags = [child.tag for child in children]
    start = tags.index(qn("w:commentRangeStart"))
    end = tags.index(qn("w:commentRangeEnd"))
    assert [index for index in range(start + 1, end) if tags[index] == qn("w:r")] == [start + 1]


def test_unmatched_text_falls_back_to_the_whole_paragraph():
    doc, paragraph = paragraphs_with_runs("甲は", "乙に支払う。")
    assert add_comment_to_matched_text(doc, paragraph, "存在しない文言", "指摘")
    children = list(paragraph._p.iterchildren())
    tags = [child.tag for child in children]
    start = tags.index(qn("w:commentRangeStart"))
    end = tags.index(qn("w:commentRangeEnd"))
    runs = [index for index in range(start + 1, end) if tags[index] == qn("w:r")]
    assert len(runs) == 2


def test_empty_match_text_comments_the_whole_paragraph():
    doc, paragraph = paragraphs_with_runs("甲は乙に支払う。")
    assert add_comment_to_matched_text(doc, paragraph, "", "指摘")
    assert len(comment_texts(doc)) == 1


def test_empty_paragraph_returns_false_and_adds_no_comment():
    doc = Document()
    paragraph = doc.add_paragraph("")
    assert add_comment_to_full_paragraph(doc, paragraph, "指摘") is False
    assert comment_texts(doc) == []


def test_hyperlink_runs_can_be_anchored():
    doc = Document()
    paragraph = doc.add_paragraph()
    paragraph._p.append(
        parse_xml(f"<w:hyperlink {nsdecls('w')}><w:r><w:t>リンク</w:t></w:r></w:hyperlink>")
    )
    assert add_comment_to_full_paragraph(doc, paragraph, "指摘") is True
    assert comment_texts(doc)[0][1] == AUTHOR


def test_paragraph_with_only_whitespace_is_not_anchorable():
    doc = Document()
    paragraph = doc.add_paragraph("   ")
    assert add_comment_to_full_paragraph(doc, paragraph, "指摘") is False


def test_verify_detects_a_tampered_author():
    doc, paragraph = paragraphs_with_runs("本文")
    comment_id = add_comment_to_runs(doc, paragraph.runs, "指摘")
    part = get_comments_part(doc)
    for comment in part.element.findall(qn("w:comment")):
        if int(comment.get(qn("w:id"))) == comment_id:
            comment.set(qn("w:author"), "Model Output")
    with pytest.raises(CommentError):
        verify_created_comments(doc)


def test_comment_text_with_xml_characters_is_escaped():
    doc, paragraph = paragraphs_with_runs("本文")
    add_comment_to_runs(doc, paragraph.runs, "A & B < C > D")
    reopened = save_and_reopen(doc)
    assert comment_texts(reopened)[0][2] == "A & B < C > D"


def test_comment_inside_table_cell_round_trips():
    doc = Document()
    table = doc.add_table(rows=1, cols=1)
    cell_paragraph = table.cell(0, 0).paragraphs[0]
    cell_paragraph.add_run("表のセル本文")
    assert add_comment_to_full_paragraph(doc, cell_paragraph, "セルへの指摘")
    reopened = save_and_reopen(doc)
    assert comment_texts(reopened)[0][2] == "セルへの指摘"


def test_comment_date_is_iso_utc():
    doc, paragraph = paragraphs_with_runs("本文")
    add_comment_to_runs(doc, paragraph.runs, "指摘")
    comment = get_comments_part(doc).element.findall(qn("w:comment"))[0]
    date = comment.get(qn("w:date"))
    assert date.endswith("Z") and "T" in date


def test_break_inside_paragraph_does_not_confuse_selection():
    doc = Document()
    paragraph = doc.add_paragraph()
    paragraph.add_run("前文")
    run2 = paragraph.add_run("本文")
    run2.add_break(WD_BREAK.LINE)
    run2.add_text("続き")
    assert add_comment_to_matched_text(doc, paragraph, "本文", "指摘")
    assert len(comment_texts(doc)) == 1
