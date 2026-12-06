"""Write findings back into the contract as inline Word comments.

The deliverable of a clause review is not a separate report — it is the contract
the reviewer already has, with each finding sitting on the sentence it rests on.
``Document.add_comment(runs, ...)`` anchors a comment to a live run, which is
what puts the note in Word's margin against the clause instead of in an
appendix nobody reads.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document
from docx.text.run import Run

from .docmodel import Article, DocumentModel, build_model, normalize
from .review import Finding

VERDICT_LABEL = {
    "compliant": "適合",
    "altered": "改変",
    "missing": "未整備",
    "contradictory": "矛盾",
}
DEFAULT_AUTHOR = "Clause Audit"
DEFAULT_INITIALS = "CA"
ARTICLE_NUMBER = re.compile(r"第\s*(\d+)\s*条")
ID_IN_COMMENT = re.compile(r"^(CS-\d{3})")


@dataclass
class InjectionReport:
    """What actually landed in the document."""

    path: Path
    injected: int = 0
    skipped: list[str] = field(default_factory=list)
    anchored: dict[str, str] = field(default_factory=dict)  # item id -> article label
    by_verdict: dict[str, int] = field(default_factory=dict)


def comment_text(finding: Finding) -> str:
    """The text a reviewer reads in the margin.

    The first token is the checksheet id so the scorer (and a human grepping the
    document) can match a comment back to its item without guessing.
    """
    label = VERDICT_LABEL.get(finding.verdict, finding.verdict)
    lines = [f"{finding.item_id}｜{label}｜重要度{finding.severity}｜{finding.category}"]
    lines.append(f"要求水準: {finding.requirement}")
    lines.append(f"所見: {finding.reason}")
    if finding.evidence:
        lines.append(f"根拠: {finding.evidence}")
    return "\n".join(lines)


def _first_run(article: Article) -> Run | None:
    for paragraph in article.paragraphs:
        for run in paragraph.runs:
            if run.text.strip():
                return run
    return None


def _run_for_evidence(article: Article, evidence: str) -> Run | None:
    """The run that contains the quoted sentence, or the head of it."""
    target = normalize(evidence)
    if not target:
        return None
    for needle in (target, target[:24], target[:12]):
        if not needle:
            continue
        for paragraph in article.paragraphs:
            if needle in paragraph.normalized:
                return paragraph.run_containing(needle)
    return None


def _resolve_article(model: DocumentModel, label: str | None) -> Article | None:
    if not label:
        return None
    match = ARTICLE_NUMBER.search(label)
    if match:
        article = model.article(int(match.group(1)))
        if article is not None:
            return article
    for article in model.articles:
        if article.heading and article.heading in label:
            return article
    return None


def heading_runs(document) -> dict[int, Run]:
    """Article heading paragraphs, by article number.

    A missing clause has no body text to hang a comment on; the heading of the
    clause that follows it is where a reviewer would write the note by hand.
    """
    found: dict[int, Run] = {}
    for paragraph in document.paragraphs:
        match = ARTICLE_NUMBER.match(normalize(paragraph.text))
        if not match or not paragraph.runs:
            continue
        run = next((r for r in paragraph.runs if r.text.strip()), None)
        if run is not None:
            found.setdefault(int(match.group(1)), run)
    return found


def _gap_run(
    model: DocumentModel, finding: Finding, headings: dict[int, Run] | None = None
) -> tuple[Run | None, str]:
    """Anchor a missing-clause comment at the gap, not at the document head.

    A clause that was never drafted has no run to hold on to. The nearest
    following article is where the reviewer would write the note by hand, so the
    comment lands on the first sentence after the hole.
    """
    label = finding.anchor_hint or ""
    match = ARTICLE_NUMBER.search(label)
    number = int(match.group(1)) if match else None

    numbered: list[tuple[int, Article]] = [
        (a.number, a) for a in model.articles if a.number is not None
    ]
    if number is not None:
        following = [a for n, a in numbered if n > number]
        preceding = [a for n, a in numbered if n < number]
        for article in following[:1] + preceding[-1:]:
            if headings and article.number is not None and article.number in headings:
                return headings[article.number], article.label
            run = _first_run(article)
            if run is not None:
                return run, article.label
    for article in model.articles:
        run = _first_run(article)
        if run is not None:
            return run, article.label
    return None, ""


def _anchor(
    model: DocumentModel, finding: Finding, headings: dict[int, Run] | None = None
) -> tuple[Run | None, str]:
    article = _resolve_article(model, finding.article)
    if article is not None:
        run = _run_for_evidence(article, finding.evidence) or _first_run(article)
        if run is not None:
            return run, article.label
    return _gap_run(model, finding, headings)


def _existing_ids(document) -> set[str]:
    try:
        comments = document.comments
    except (KeyError, AttributeError):
        return set()
    found: set[str] = set()
    for comment in comments:
        match = ID_IN_COMMENT.match((comment.text or "").strip())
        if match:
            found.add(match.group(1))
    return found


def _order_key(finding: Finding) -> tuple[int, str]:
    match = ARTICLE_NUMBER.search(finding.article or finding.anchor_hint or "")
    return (int(match.group(1)) if match else 999, finding.item_id)


def inject_comments(
    source: str | Path,
    findings: list[Finding],
    output: str | Path,
    author: str = DEFAULT_AUTHOR,
    initials: str = DEFAULT_INITIALS,
) -> InjectionReport:
    """Copy ``source`` to ``output`` with one comment per defect.

    Compliant findings are deliberately not commented: a review that annotates
    the 90% that is fine buries the 10% that is not.
    """
    source = Path(source)
    output = Path(output)
    document = Document(str(source))
    model = build_model(document, source)
    report = InjectionReport(path=output)

    headings = heading_runs(document)
    already = _existing_ids(document)
    for finding in sorted((f for f in findings if f.is_defect), key=_order_key):
        if finding.item_id in already:
            report.skipped.append(f"{finding.item_id}: already commented")
            continue
        run, where = _anchor(model, finding, headings)
        if run is None:
            report.skipped.append(f"{finding.item_id}: no anchor in {source.name}")
            continue
        document.add_comment(run, text=comment_text(finding), author=author, initials=initials)
        report.injected += 1
        report.anchored[finding.item_id] = where
        report.by_verdict[finding.verdict] = report.by_verdict.get(finding.verdict, 0) + 1

    output.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(output))
    return report
