"""Score the delivered artefact, not the objects still in memory.

The pipeline can believe whatever it likes about its own findings; what a
reviewer receives is a .docx full of comments. This module opens that file,
reads the verdicts back out of the comment text, and compares them with the
independently authored ground truth — which is the difference between a number
that is measured and a number that is asserted.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import yaml
from docx import Document

from .inject import VERDICT_LABEL
from .review import ALTERED, COMPLIANT, CONTRADICTORY, MISSING

LABEL_VERDICT = {label: verdict for verdict, label in VERDICT_LABEL.items()}
ID_IN_COMMENT = re.compile(r"^(CS-\d{3})")
VERDICT_IN_COMMENT = re.compile(r"^CS-\d{3}｜(?P<label>[^｜]+)｜")
ARTICLE_HEADING = re.compile(r"^第\s*(?P<number>\d+)\s*条")
COMMENT_START = re.compile(r'<w:commentRangeStart w:id="(?P<id>\d+)"')


@dataclass
class Miss:
    item_id: str
    expected: str
    actual: str


@dataclass
class ScoreReport:
    document: str
    total: int
    correct: int
    misses: list[Miss] = field(default_factory=list)
    confusion: dict[tuple[str, str], int] = field(default_factory=dict)
    anchored: int = 0
    anchor_total: int = 0
    commented: int = 0

    @property
    def accuracy(self) -> float:
        return self.correct / self.total if self.total else 0.0

    @property
    def anchor_accuracy(self) -> float | None:
        return self.anchored / self.anchor_total if self.anchor_total else None

    @property
    def defect_counts(self) -> dict[str, int]:
        flagged = sum(n for (truth, actual), n in self.confusion.items() if actual != COMPLIANT)
        real = sum(n for (truth, _), n in self.confusion.items() if truth != COMPLIANT)
        hit = sum(
            n
            for (truth, actual), n in self.confusion.items()
            if truth != COMPLIANT and actual != COMPLIANT
        )
        return {"flagged": flagged, "real": real, "hit": hit}

    @property
    def defect_precision(self) -> float:
        counts = self.defect_counts
        return counts["hit"] / counts["flagged"] if counts["flagged"] else 1.0

    @property
    def defect_recall(self) -> float:
        counts = self.defect_counts
        return counts["hit"] / counts["real"] if counts["real"] else 1.0


def read_verdicts(path: str | Path) -> dict[str, str]:
    """Verdicts as a reviewer would read them off the page.

    A checksheet item with no comment is compliant — that is exactly the
    inference a human makes, so the scorer makes it too rather than peeking at
    the pipeline's output.
    """
    verdicts: dict[str, str] = {}
    for comment in Document(str(path)).comments:
        text = (comment.text or "").strip()
        match = ID_IN_COMMENT.match(text)
        if not match:
            continue
        label = VERDICT_IN_COMMENT.match(text)
        verdict = LABEL_VERDICT.get(label.group("label"), ALTERED) if label else ALTERED
        verdicts[match.group(1)] = verdict
    return verdicts


def _paragraph_articles(document) -> list[tuple[int, str]]:
    """(paragraph index, article label) for every body paragraph."""
    rows: list[tuple[int, str]] = []
    current = ""
    for index, paragraph in enumerate(document.paragraphs):
        heading = ARTICLE_HEADING.match(paragraph.text.strip())
        if heading:
            current = paragraph.text.strip()
        rows.append((index, current))
    return rows


def _comment_paragraphs(document) -> dict[str, int]:
    """Comment id -> index of the paragraph its range starts in."""
    found: dict[str, int] = {}
    for index, paragraph in enumerate(document.paragraphs):
        for comment_id in COMMENT_START.findall(paragraph._p.xml):
            found.setdefault(comment_id, index)
    return found


def heading_token(article_label: str) -> str:
    """``第13条（帳簿及び記録の保存）`` -> ``帳簿及び記録の保存``.

    Contracts renumber when a clause is missing, so a comment has to be checked
    against the *heading* it was expected on, not the number the checksheet
    happens to use.
    """
    if "（" in article_label:
        return article_label.split("（", 1)[1].rstrip("）").strip()
    return article_label.strip()


def anchor_is_right(verdict: str, expected_label: str, landed: str, body: str) -> bool:
    """Did the comment land on a clause the finding is actually about?

    For a contradiction that is the offending clause, which the comment text
    names; for everything else it is the clause the checksheet item points at.
    """
    token = heading_token(expected_label)
    if token and token in landed:
        return True
    if verdict == CONTRADICTORY:
        return bool(landed) and landed in body
    return False


def score_document(
    path: str | Path,
    expected: dict[str, str],
    headings: dict[str, str] | None = None,
) -> ScoreReport:
    """Compare the comments in ``path`` with ``expected``.

    ``headings`` maps item id -> the article heading the checksheet expects, so
    the report can also say whether the comment landed on the right clause.
    """
    path = Path(path)
    actual = read_verdicts(path)
    report = ScoreReport(document=path.stem, total=len(expected), correct=0)
    report.commented = len(actual)

    for item_id, truth in expected.items():
        predicted = actual.get(item_id, COMPLIANT)
        key = (truth, predicted)
        report.confusion[key] = report.confusion.get(key, 0) + 1
        if truth == predicted:
            report.correct += 1
        else:
            report.misses.append(Miss(item_id, truth, predicted))

    if headings:
        document = Document(str(path))
        article_of_paragraph = dict(_paragraph_articles(document))
        comment_paragraph = _comment_paragraphs(document)
        for comment in document.comments:
            text = (comment.text or "").strip()
            match = ID_IN_COMMENT.match(text)
            if not match or match.group(1) not in headings:
                continue
            label = VERDICT_IN_COMMENT.match(text)
            verdict = LABEL_VERDICT.get(label.group("label"), ALTERED) if label else ALTERED
            if verdict == MISSING:
                continue  # a gap comment sits on the following heading by design
            index = comment_paragraph.get(str(comment.comment_id))
            if index is None:
                continue
            report.anchor_total += 1
            landed = article_of_paragraph.get(index, "")
            if anchor_is_right(verdict, headings[match.group(1)], landed, text):
                report.anchored += 1

    return report


def load_expected(path: str | Path) -> dict[str, dict[str, str]]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return {
        name: body.get("verdicts", {}) for name, body in (data.get("documents") or {}).items()
    }


def load_headings(checksheet_path: str | Path) -> dict[str, str]:
    from .extract import extract_checksheet

    return {item.id: item.article for item in extract_checksheet(checksheet_path).items}


def score_directory(
    out_dir: str | Path,
    expected: dict[str, dict[str, str]],
    headings: dict[str, str] | None = None,
) -> list[ScoreReport]:
    out_dir = Path(out_dir)
    reports: list[ScoreReport] = []
    for name, verdicts in expected.items():
        path = out_dir / f"{name}.reviewed.docx"
        if not path.exists():
            continue
        reports.append(score_document(path, verdicts, headings))
    return reports


def aggregate(reports: Iterable[ScoreReport]) -> ScoreReport:
    total = ScoreReport(document="all", total=0, correct=0)
    for report in reports:
        total.total += report.total
        total.correct += report.correct
        total.misses.extend(report.misses)
        total.commented += report.commented
        total.anchored += report.anchored
        total.anchor_total += report.anchor_total
        for key, count in report.confusion.items():
            total.confusion[key] = total.confusion.get(key, 0) + count
    total.misses.sort(key=lambda m: (m.item_id, m.expected))
    return total


def render(report: ScoreReport) -> str:
    lines = [
        f"accuracy {report.correct}/{report.total} = {report.accuracy:.1%}",
    ]
    if report.anchor_accuracy is not None:
        lines.append(
            f"anchor accuracy {report.anchored}/{report.anchor_total} = {report.anchor_accuracy:.1%}"
        )
    lines.append(
        f"defect precision {report.defect_precision:.1%} "
        f"recall {report.defect_recall:.1%} "
        f"({report.defect_counts['hit']}/{report.defect_counts['real']} defects found)"
    )
    lines.append("")
    lines.append("confusion (truth -> actual):")
    order = {v: i for i, v in enumerate((COMPLIANT, ALTERED, CONTRADICTORY, MISSING))}
    for (truth, actual), count in sorted(
        report.confusion.items(), key=lambda kv: (order.get(kv[0][0], 9), order.get(kv[0][1], 9))
    ):
        mark = "" if truth == actual else "   <-- miss"
        lines.append(f"  {truth:14s} -> {actual:14s} {count:3d}{mark}")
    if report.misses:
        lines.append("")
        lines.append("misses:")
        for miss in report.misses:
            lines.append(f"  {miss.item_id}: expected {miss.expected}, got {miss.actual}")
    return "\n".join(lines)


def to_json(reports: list[ScoreReport]) -> str:
    payload: dict[str, Any] = {
        "documents": [
            {
                "document": report.document,
                "total": report.total,
                "correct": report.correct,
                "accuracy": round(report.accuracy, 4),
                "anchor_accuracy": (
                    round(report.anchor_accuracy, 4)
                    if report.anchor_accuracy is not None
                    else None
                ),
                "defect_precision": round(report.defect_precision, 4),
                "defect_recall": round(report.defect_recall, 4),
                "misses": [
                    {"item": m.item_id, "expected": m.expected, "actual": m.actual}
                    for m in report.misses
                ],
            }
            for report in reports
        ]
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
