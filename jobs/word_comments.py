"""Write Word comments as OOXML.

Older python-docx releases have no comment API, so the comment part and the
anchoring elements are written directly. Existing human comments are never
modified: new ids continue after the highest existing id and the author is a
constant, never model output.
"""

from __future__ import annotations

import unicodedata
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from docx.opc.packuri import PackURI
from docx.opc.part import XmlPart
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.text.run import Run

COMMENTS_RELTYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
COMMENTS_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
)
COMMENTS_PARTNAME = "/word/comments.xml"
AUTHOR = "AI Review"
INITIALS = "AI"


class CommentError(RuntimeError):
    """The comment part is missing or a created comment failed verification."""


def _run_element(run: Run | object):
    element = getattr(run, "_r", None)
    return element if element is not None else run


def _run_text(element) -> str:
    return "".join(node.text or "" for node in element.iter(qn("w:t")))


def get_comments_part(doc):
    """Return the comments part, creating ``/word/comments.xml`` when absent."""
    for rel in doc.part.rels.values():
        if rel.reltype == COMMENTS_RELTYPE:
            return rel.target_part
    root = parse_xml(f"<w:comments {nsdecls('w')}/>")
    part = XmlPart(PackURI(COMMENTS_PARTNAME), COMMENTS_CONTENT_TYPE, root, doc.part.package)
    doc.part.relate_to(part, COMMENTS_RELTYPE)
    return part


def next_comment_id(doc) -> int:
    """One more than the highest existing comment id (0 when there are none)."""
    comments = get_comments_part(doc).element
    ids = []
    for comment in comments.findall(qn("w:comment")):
        raw = comment.get(qn("w:id"))
        if raw is not None and str(raw).lstrip("-").isdigit():
            ids.append(int(raw))
    return max(ids) + 1 if ids else 0


def _created_ids(doc) -> set[int]:
    return doc.__dict__.setdefault("_ai_comment_ids", set())


def _comment_xml(comment_id: int, text: str) -> str:
    date = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = (text or "").split("\n")
    paragraphs = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>' for line in lines
    )
    return (
        f'<w:comment {nsdecls("w")} w:id="{comment_id}" w:author="{AUTHOR}" '
        f'w:initials="{INITIALS}" w:date="{date}">{paragraphs}</w:comment>'
    )


def add_comment_to_runs(doc, runs, text: str) -> int:
    """Attach one comment to ``runs`` and return its id.

    ``runs`` is a non-empty sequence of :class:`docx.text.run.Run` objects (or
    raw ``w:r`` elements). The range start/end are siblings of the runs, as
    Word expects.
    """
    elements = [_run_element(run) for run in runs]
    if not elements:
        raise CommentError("a comment needs at least one run to anchor to")

    part = get_comments_part(doc)
    comment_id = next_comment_id(doc)
    part.element.append(parse_xml(_comment_xml(comment_id, text)))

    start = parse_xml(f'<w:commentRangeStart {nsdecls("w")} w:id="{comment_id}"/>')
    end = parse_xml(f'<w:commentRangeEnd {nsdecls("w")} w:id="{comment_id}"/>')
    reference = parse_xml(
        f'<w:r {nsdecls("w")}><w:rPr><w:rStyle w:val="CommentReference"/></w:rPr>'
        f'<w:commentReference w:id="{comment_id}"/></w:r>'
    )
    elements[0].addprevious(start)
    elements[-1].addnext(end)
    end.addnext(reference)
    _created_ids(doc).add(comment_id)
    return comment_id


def add_comment_to_full_paragraph(doc, paragraph, text: str) -> bool:
    """Comment the whole paragraph; ``False`` when it has no anchorable text.

    Falls back to runs inside hyperlinks before giving up. Callers must count
    only ``True`` results.
    """
    runs = [run for run in paragraph.runs if run.text.strip()]
    if not runs:
        hyperlink_runs = [
            element
            for element in paragraph._p.xpath(".//w:hyperlink//w:r")
            if _run_text(element).strip()
        ]
        if not hyperlink_runs:
            return False
        add_comment_to_runs(doc, hyperlink_runs, text)
        return True
    add_comment_to_runs(doc, runs, text)
    return True


def _normalized_units(text: str) -> list[tuple[str, int]]:
    """NFKC-fold, drop whitespace, and keep the source character index per unit."""
    units: list[tuple[str, int]] = []
    for index, char in enumerate(text):
        for folded in unicodedata.normalize("NFKC", char):
            if not folded.isspace():
                units.append((folded, index))
    return units


def _select_runs(runs: list[Run], texts: list[str], start: int, end: int) -> list[Run]:
    selected: list[Run] = []
    offset = 0
    for run, text in zip(runs, texts, strict=False):
        run_start, run_end = offset, offset + len(text)
        if run_end > start and run_start < end:
            selected.append(run)
        offset = run_end
    return selected


def add_comment_to_matched_text(doc, paragraph, text: str, comment: str) -> bool:
    """Anchor a comment to ``text`` inside ``paragraph``.

    Empty ``text`` comments the whole paragraph. The match is tried on the exact
    text first and then on an NFKC/whitespace-normalised form (full-width versus
    half-width digits, spacing). If the substring is not found at all, the
    whole paragraph is used. Returns ``False`` only when nothing could anchor.
    """
    if not (text or "").strip():
        return add_comment_to_full_paragraph(doc, paragraph, comment)
    runs = [run for run in paragraph.runs if run.text.strip()]
    if not runs:
        return add_comment_to_full_paragraph(doc, paragraph, comment)
    texts = [run.text for run in runs]
    haystack = "".join(texts)

    offset = haystack.find(text)
    if offset != -1:
        selected = _select_runs(runs, texts, offset, offset + len(text))
        if selected:
            add_comment_to_runs(doc, selected, comment)
            return True

    units = _normalized_units(haystack)
    normalized_haystack = "".join(unit for unit, _ in units)
    normalized_needle = "".join(unit for unit, _ in _normalized_units(text))
    if normalized_needle:
        norm_start = normalized_haystack.find(normalized_needle)
        if norm_start != -1:
            norm_end = norm_start + len(normalized_needle)
            start = units[norm_start][1]
            end = units[norm_end - 1][1] + 1
            selected = _select_runs(runs, texts, start, end)
            if selected:
                add_comment_to_runs(doc, selected, comment)
                return True

    return add_comment_to_full_paragraph(doc, paragraph, comment)


def verify_created_comments(doc) -> None:
    """Raise when any comment created in this session is missing or has a foreign author."""
    part = get_comments_part(doc)
    by_id = {}
    for comment in part.element.findall(qn("w:comment")):
        raw = comment.get(qn("w:id"))
        if raw is not None:
            by_id[int(raw)] = comment
    bad = [
        comment_id
        for comment_id in sorted(_created_ids(doc))
        if comment_id not in by_id or by_id[comment_id].get(qn("w:author")) != AUTHOR
    ]
    if bad:
        raise CommentError(f"created comments failed verification: {bad}")
