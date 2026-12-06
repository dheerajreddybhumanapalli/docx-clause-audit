from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document
from docx.text.run import Run

from clause_audit.docmodel import normalize, parse_document

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.mark.parametrize("name", ["tpa-01.docx", "tpa-02.docx", "tpa-03.docx"])
def test_each_contract_has_22_articles(name: str) -> None:
    model = parse_document(FIXTURES / name)
    assert len(model.articles) == 22
    assert [a.number for a in model.articles] == list(range(1, 23))


def test_headings_are_labelled_with_number_and_title() -> None:
    model = parse_document(FIXTURES / "tpa-01.docx")
    fifth, last = model.article(5), model.article(22)
    assert fifth is not None and last is not None
    assert fifth.label == "第5条（再委託）"
    assert last.heading == "準拠法、管轄及び協議"


def test_preamble_is_kept_out_of_the_first_article() -> None:
    model = parse_document(FIXTURES / "tpa-01.docx")
    first = model.article(1)
    assert first is not None
    assert "みなと健康保険組合" in model.preamble
    assert "みなと健康保険組合" not in first.text


def test_runs_are_live_objects_bound_to_their_paragraph() -> None:
    """The injector needs the live Run, not a copy of its text."""
    model = parse_document(FIXTURES / "tpa-01.docx")
    article = model.article(5)
    assert article is not None
    paragraph_ref = article.paragraphs[0]
    run = paragraph_ref.runs[0]
    assert isinstance(run, Run)
    assert run._parent is paragraph_ref.paragraph
    assert run.text in paragraph_ref.paragraph.text


def test_sentences_come_back_with_their_run() -> None:
    model = parse_document(FIXTURES / "tpa-01.docx")
    sixth = model.article(6)
    assert sixth is not None
    sentences = sixth.sentences()
    assert any("翌々月末日" in sentence for sentence, _, _ in sentences)
    for sentence, paragraph, run in sentences:
        assert sentence in paragraph.text
        assert run.text.strip()


def test_fullwidth_digits_and_spacing_are_tolerated(tmp_path: Path) -> None:
    path = tmp_path / "fullwidth.docx"
    document = Document()
    document.add_paragraph("前文。")
    heading = document.add_paragraph()
    heading.add_run("第１条（目的）").bold = True
    document.add_paragraph("本文。")
    spaced = document.add_paragraph()
    spaced.add_run("第 2 条 (定義)").bold = True
    document.add_paragraph("定義の本文。")
    document.save(str(path))

    model = parse_document(path)
    assert [a.number for a in model.articles] == [1, 2]
    second = model.article(2)
    assert second is not None and second.heading == "定義"
    assert model.preamble == "前文。"


def test_appendix_becomes_its_own_segment(tmp_path: Path) -> None:
    path = tmp_path / "appendix.docx"
    document = Document()
    heading = document.add_paragraph()
    heading.add_run("第1条（目的）").bold = True
    document.add_paragraph("本文。")
    appendix = document.add_paragraph()
    appendix.add_run("附則").bold = True
    document.add_paragraph("本契約は2026年4月1日から効力を生ずる。")
    document.save(str(path))

    model = parse_document(path)
    assert [a.number for a in model.articles] == [1, None]
    assert model.articles[-1].heading == "附則"
    assert "2026年4月1日" in model.articles[-1].text


def test_normalize_folds_width_and_space() -> None:
    assert normalize("第１条（目的）　本文") == "第1条(目的)本文"
