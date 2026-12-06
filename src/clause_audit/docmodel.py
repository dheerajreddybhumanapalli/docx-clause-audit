"""Turn a TPA .docx into articles, keeping the run objects that comments anchor to.

The contract arrives as a Word document with one paragraph per clause and a
heading paragraph of the form ``第5条（再委託）``. Everything downstream works on
:class:`Article` objects, but the original :class:`docx.text.run.Run` objects are
kept on every paragraph: ``Document.add_comment()`` needs a real run, and the
whole point of the demo is that the finding lands on the clause it rests on.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document
from docx.document import Document as DocxDocument
from docx.text.paragraph import Paragraph
from docx.text.run import Run

# ``第5条（再委託）`` / ``第５条`` / ``第 5 条 (再委託)``
HEADING = re.compile(
    r"^第\s*(?P<number>[0-9０-９]+)\s*条\s*(?:[（(]\s*(?P<heading>[^）)]*?)\s*[）)])?\s*$"
)
APPENDIX = re.compile(r"^(附則|別紙)\s*(?:[（(]\s*(?P<heading>[^）)]*?)\s*[）)])?\s*$")
SPACE = re.compile(r"[\s\u3000]+")


def normalize(text: str) -> str:
    """NFKC-fold and strip whitespace so matching does not depend on layout.

    Full-width digits become ASCII, ``１`` -> ``1``, and ideographic spaces go
    away. Punctuation is left alone: Japanese clause text depends on it.
    """
    return SPACE.sub("", unicodedata.normalize("NFKC", text))


def _to_int(text: str) -> int:
    return int(unicodedata.normalize("NFKC", text))


@dataclass
class ParagraphRef:
    """A body paragraph with the runs that carry its text."""

    index: int
    paragraph: Paragraph
    runs: list[Run] = field(default_factory=list)

    @property
    def text(self) -> str:
        return self.paragraph.text

    @property
    def normalized(self) -> str:
        return normalize(self.text)

    def run_containing(self, needle: str) -> Run | None:
        """First run whose normalised text contains ``needle``.

        Falls back to the first non-empty run: a finding must always anchor
        somewhere inside the clause it concerns.
        """
        target = normalize(needle)
        if target:
            for run in self.runs:
                if target in normalize(run.text):
                    return run
        for run in self.runs:
            if run.text.strip():
                return run
        return None


@dataclass
class Article:
    number: int | None
    heading: str
    paragraphs: list[ParagraphRef]

    @property
    def label(self) -> str:
        if self.number is None:
            return self.heading or "附則"
        suffix = f"（{self.heading}）" if self.heading else ""
        return f"第{self.number}条{suffix}"

    @property
    def text(self) -> str:
        return "".join(p.text for p in self.paragraphs)

    @property
    def normalized(self) -> str:
        return normalize(self.text)

    def sentences(self) -> list[tuple[str, ParagraphRef, Run]]:
        """(sentence, paragraph, run) triples, one per run.

        The fixture builder puts one sentence per run, which is what makes a
        clause-level anchor possible; runs that were split mid-sentence simply
        yield shorter fragments.
        """
        out: list[tuple[str, ParagraphRef, Run]] = []
        for paragraph in self.paragraphs:
            for run in paragraph.runs:
                if run.text.strip():
                    out.append((run.text.strip(), paragraph, run))
        return out


@dataclass
class DocumentModel:
    path: Path
    title: str
    preamble: str
    articles: list[Article]

    def article(self, number: int) -> Article | None:
        for article in self.articles:
            if article.number == number:
                return article
        return None

    @property
    def text(self) -> str:
        return self.preamble + "".join(a.text for a in self.articles)


def parse_document(path: str | Path) -> DocumentModel:
    """Parse a contract file into preamble + articles."""
    path = Path(path)
    return build_model(Document(str(path)), path)


def build_model(document: DocxDocument, path: str | Path) -> DocumentModel:
    """Build the model from an already-open document.

    Injection has to add comments to the *same* document instance it parsed:
    a :class:`Run` from a second ``Document`` object is detached from the file
    that gets saved, and the comment silently disappears.
    """
    path = Path(path)

    preamble_parts: list[str] = []
    articles: list[Article] = []
    current: Article | None = None

    for index, paragraph in enumerate(document.paragraphs):
        text = paragraph.text.strip()
        if not text:
            continue

        heading = HEADING.match(normalize(text))
        appendix = APPENDIX.match(normalize(text))
        is_heading = paragraph.runs and all(run.bold for run in paragraph.runs if run.text.strip())

        if heading:
            current = Article(
                number=_to_int(heading.group("number")),
                heading=(heading.group("heading") or "").strip(),
                paragraphs=[],
            )
            articles.append(current)
            continue

        if appendix and is_heading:
            current = Article(
                number=None,
                heading=(appendix.group("heading") or appendix.group(1)).strip(),
                paragraphs=[],
            )
            articles.append(current)
            continue

        ref = ParagraphRef(index=index, paragraph=paragraph, runs=list(paragraph.runs))
        if current is None:
            preamble_parts.append(text)
        else:
            current.paragraphs.append(ref)

    title = path.stem
    for paragraph in document.paragraphs[:3]:
        if paragraph.text.strip() and not HEADING.match(normalize(paragraph.text.strip())):
            title = paragraph.text.strip()
            break

    return DocumentModel(
        path=path,
        title=title,
        preamble="".join(preamble_parts),
        articles=articles,
    )
