"""Build the fictional fixture documents.

Sources are YAML so the contracts are diffable and reviewable; the audit
pipeline only ever sees the generated .docx, because that is what arrives from
a counterparty in practice.

    python scripts/build_fixtures.py

Every document produced here is fictional. See fixtures/master-agreement.md.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml
from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
SOURCE = FIXTURES / "source"

JAPANESE_FONT = "Yu Mincho"

# Sentence terminator kept on the preceding run: Word anchors comments to runs,
# so one sentence per run gives the injector a meaningful unit to attach to.
SENTENCE_SPLIT = re.compile(r"(?<=。)")


def _set_default_font(document: DocxDocument) -> None:
    style = document.styles["Normal"]
    style.font.name = JAPANESE_FONT
    style.font.size = Pt(10.5)
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), JAPANESE_FONT)
    rfonts.set(qn("w:ascii"), JAPANESE_FONT)
    rfonts.set(qn("w:hAnsi"), JAPANESE_FONT)


def _title(document: DocxDocument, text: str) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run(text)
    run.bold = True
    run.font.size = Pt(15)


def build_contract(path: Path) -> Path:
    """Render one TPA contract YAML into a .docx."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    meta = data["meta"]

    document = Document()
    _set_default_font(document)
    _title(document, meta["contract_title"])

    for sentence in data.get("preamble", []):
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(6)
        for chunk in SENTENCE_SPLIT.split(sentence):
            if chunk:
                paragraph.add_run(chunk)

    for article in data["articles"]:
        heading = document.add_paragraph()
        heading.paragraph_format.space_before = Pt(10)
        heading.paragraph_format.space_after = Pt(4)
        heading_run = heading.add_run(f"第{article['number']}条（{article['heading']}）")
        heading_run.bold = True

        for text in article["paragraphs"]:
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.first_line_indent = Cm(1.0)
            for chunk in SENTENCE_SPLIT.split(text):
                if chunk:
                    paragraph.add_run(chunk)

    out = FIXTURES / f"{meta['id']}.docx"
    document.save(str(out))
    return out


def build_checksheet(source: Path) -> Path:
    """Render the 75-item checksheet as a Word table.

    The extraction stage reads this table back; nothing downstream sees the
    YAML.
    """
    data = yaml.safe_load(source.read_text(encoding="utf-8"))
    items = data["items"]

    document = Document()
    _set_default_font(document)
    _title(document, data["meta"]["title"])

    subtitle = document.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.add_run(
        f"版 {data['meta']['version']} / 全{len(items)}項目 / 根拠: {data['meta']['basis']}"
    ).font.size = Pt(9)

    note = document.add_paragraph()
    note.add_run(
        "本チェックシートは架空の文書であり、実在の保険者・第三者事務処理機関・"
        "行政機関とは関係がない。"
    ).font.size = Pt(9)

    table = document.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    header = ["項番", "条項", "カテゴリ", "要求事項", "重要度"]
    for cell, text in zip(table.rows[0].cells, header, strict=True):
        cell.text = ""
        run = cell.paragraphs[0].add_run(text)
        run.bold = True
        run.font.size = Pt(9)

    for item in items:
        cells = table.add_row().cells
        values = [
            item["id"],
            f"{item['article']}（{item['heading']}）",
            item["category"],
            item["requirement"],
            item["severity"],
        ]
        for cell, value in zip(cells, values, strict=True):
            cell.text = ""
            run = cell.paragraphs[0].add_run(value)
            run.font.size = Pt(9)

    widths = [Cm(2.0), Cm(3.2), Cm(2.4), Cm(8.4), Cm(1.4)]
    for row in table.rows:
        for cell, width in zip(row.cells, widths, strict=True):
            cell.width = width

    out = FIXTURES / "checksheet-75.docx"
    document.save(str(out))
    return out


def main() -> int:
    built = [build_checksheet(SOURCE / "checksheet-75.yaml")]
    for source in sorted(SOURCE.glob("tpa-*.yaml")):
        built.append(build_contract(source))
    for path in built:
        print(f"built {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
