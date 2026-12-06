"""Bidirectional review: checksheet -> contract, and contract -> checksheet.

Two directions, because an audit that only looks one way misses both failure
modes:

* **forward** — for every checksheet item, does the contract carry the
  requirement? The answer is ``compliant`` / ``altered`` / ``missing``.
* **reverse** — for every obligation in the contract, does the checksheet ask
  about it? An obligation nobody checks is an observation, not a defect, but it
  is exactly what a reviewer wants to see before signing.

Two judges:

* :class:`OfflineJudge` — deterministic, no network. Aligns by 条 heading and
  character-bigram coverage, compares quantified commitments (see
  :mod:`clause_audit.values`). This is the CI backend and the baseline.
* :class:`LLMJudge` — the production shape: one bounded call per (item,
  article) pair, strict JSON out, cached by content hash.

The model never decides document structure: articles and runs come from the
parser, so a judgement can only ever be "about" a clause the parser found.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Protocol

from clause_audit.docmodel import Article, DocumentModel, normalize
from clause_audit.extract import ChecksheetItem
from clause_audit.values import (
    FAMILY_LABEL,
    Value,
    by_family,
    extract_values,
    fold,
)

COMPLIANT = "compliant"
ALTERED = "altered"
MISSING = "missing"
CONTRADICTORY = "contradictory"
VERDICTS = (COMPLIANT, ALTERED, MISSING, CONTRADICTORY)

SEVERITY_ORDER = {"高": 0, "中": 1, "低": 2}


@dataclass
class ReviewConfig:
    align_min: float = 0.34
    coverage_min: float = 0.34
    reverse_min: float = 0.30
    contradiction_min: float = 0.35
    anchor_gram: int = 4
    min_reverse_length: int = 20
    boilerplate: frozenset[str] = frozenset()


@dataclass
class Finding:
    item_id: str
    verdict: str
    article: str | None
    evidence: str
    reason: str
    confidence: float
    severity: str
    category: str
    requirement: str
    anchor_hint: str = ""

    @property
    def is_defect(self) -> bool:
        return self.verdict != COMPLIANT


@dataclass
class Observation:
    """An obligation in the contract that the checksheet does not ask about."""

    article: str
    sentence: str
    best_item: str | None
    coverage: float


@dataclass
class ReviewResult:
    document: str
    findings: list[Finding]
    observations: list[Observation]
    judge: str
    warnings: list[str] = field(default_factory=list)

    def by_item(self, item_id: str) -> Finding | None:
        for finding in self.findings:
            if finding.item_id == item_id:
                return finding
        return None

    @property
    def defects(self) -> list[Finding]:
        return [f for f in self.findings if f.is_defect]


CONTENT_CHAR = re.compile(r"[\u4e00-\u9fff\u30a1-\u30fa]")


def bigrams(text: str) -> set[str]:
    """Character bigrams that carry content.

    Bigrams made only of hiragana (``こと``, ``られ``, ``てい``) are grammar, not
    substance: they are shared by every clause and by every requirement, so
    counting them makes a clause that says nothing look half-compliant.
    """
    folded = fold(text)
    return {
        folded[i : i + 2] for i in range(len(folded) - 1) if CONTENT_CHAR.search(folded[i : i + 2])
    }


def compute_boilerplate(requirements: list[str], share: float = 0.4) -> frozenset[str]:
    """Bigrams that appear in most requirements are the checksheet's own boilerplate.

    ``〜ことが定められていること`` contributes bigrams like ``定め``, ``られ``,
    ``るこ`` to every item; counting them as evidence inflates coverage equally
    for a clause that says nothing. Dropping them is measured from the
    checksheet itself rather than hard-coded.
    """
    document_frequency: Counter[str] = Counter()
    for requirement in requirements:
        document_frequency.update(bigrams(requirement))
    threshold = max(2, int(share * len(requirements)))
    return frozenset(gram for gram, count in document_frequency.items() if count >= threshold)


def coverage(requirement: str, text: str, boilerplate: frozenset[str] = frozenset()) -> float:
    """Share of the requirement's content bigrams present in ``text``.

    Japanese has no word boundaries, so character bigrams are the cheapest
    signal that survives normal drafting. It is a blunt instrument — paraphrase
    is exactly where it fails, which is why the production system ran an LLM
    judge.
    """
    required = bigrams(requirement) - boilerplate
    if not required:
        return 0.0
    return len(required & bigrams(text)) / len(required)


def heading_score(item: ChecksheetItem, article: Article) -> float:
    if not item.heading:
        return 0.0
    if article.heading == item.heading:
        return 1.0
    if item.heading in article.heading or article.heading in item.heading:
        return 0.9
    return 0.0


def align(
    item: ChecksheetItem,
    document: DocumentModel,
    config: ReviewConfig,
) -> tuple[Article | None, float]:
    """Best article for an item, or ``None`` when nothing plausibly matches."""
    best: Article | None = None
    best_score = 0.0
    for article in document.articles:
        score = 0.55 * heading_score(item, article) + 0.45 * coverage(
            item.requirement, article.normalized, config.boilerplate
        )
        if article.number == item.article_number:
            score += 0.03
        if score > best_score:
            best, best_score = article, score
    if best_score < config.align_min:
        return None, best_score
    return best, best_score


def _sentence_for(article: Article, value: Value) -> str:
    for sentence, _, _ in article.sentences():
        if fold(value.raw) in fold(sentence):
            return sentence.strip()
    return _best_sentence(article, value.raw)


def _best_sentence(
    article: Article, requirement: str, boilerplate: frozenset[str] = frozenset()
) -> str:
    best, best_cov = "", -1.0
    for sentence, _, _ in article.sentences():
        score = coverage(requirement, sentence, boilerplate)
        if score > best_cov:
            best, best_cov = sentence.strip(), score
    return best


class Judge(Protocol):
    name: str

    def judge(
        self, item: ChecksheetItem, article: Article, context: str = ""
    ) -> tuple[str, str, str, float]:
        """Return ``(verdict, evidence, reason, confidence)``.

        ``context`` is the contract's front matter: parties, purpose and dates
        often live there rather than in the numbered clauses.
        """
        ...


class OfflineJudge:
    """Deterministic judge: heading alignment, value diffing, bigram coverage."""

    name = "offline"

    def __init__(self, config: ReviewConfig | None = None) -> None:
        self.config = config or ReviewConfig()

    def judge(
        self, item: ChecksheetItem, article: Article, context: str = ""
    ) -> tuple[str, str, str, float]:
        required = by_family(extract_values(item.requirement))
        present = by_family(extract_values(article.text))

        matched = 0
        for family, values in required.items():
            if family not in present:
                continue
            if any(candidate in present[family] for candidate in values):
                matched += 1
                continue
            actual = present[family][0]
            return (
                ALTERED,
                _sentence_for(article, actual),
                (
                    f"要求は「{values[0].raw}」だが、{article.label}は「{actual.raw}」としている"
                    f"（{FAMILY_LABEL[family]}）。"
                ),
                0.9,
            )

        if required and matched == len(required):
            # The quantified commitment matches even if the drafting differs.
            return (
                COMPLIANT,
                _best_sentence(article, item.requirement, self.config.boilerplate),
                f"{article.label}が要求する数値を満たしている。",
                0.85,
            )

        text = article.normalized + normalize(context)
        score = coverage(item.requirement, text, self.config.boilerplate)
        if score < self.config.coverage_min:
            return (
                ALTERED,
                _best_sentence(article, item.requirement, self.config.boilerplate),
                f"{article.label}に要求事項の主要素が見当たらない（語彙一致 {score:.0%}）。",
                0.55,
            )
        return (
            COMPLIANT,
            _best_sentence(article, item.requirement, self.config.boilerplate),
            f"{article.label}が要求事項を満たしている（語彙一致 {score:.0%}）。",
            min(0.99, 0.5 + score / 2),
        )


VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["compliant", "altered"]},
        "evidence": {"type": "string"},
        "reason": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": ["verdict", "evidence", "reason", "confidence"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = (
    "あなたは医療保険者側の契約監査人である。チェックシートの要求事項が、被監査契約の"
    "該当条項で満たされているかを判定する。判定は compliant（満たしている）又は "
    "altered（条項はあるが要求から改変されている）のいずれかとする。根拠は条項の原文を"
    "そのまま引用し、日本語で簡潔に述べる。推測で補完してはならない。"
)


class LLMJudge:
    """Production judge: one bounded call per (item, article) pair."""

    name = "llm"

    def __init__(self, client: Any) -> None:
        self.client = client

    def judge(self, item: ChecksheetItem, article: Article) -> tuple[str, str, str, float]:
        payload = {
            "checksheet_item": {
                "id": item.id,
                "article": item.article,
                "category": item.category,
                "requirement": item.requirement,
                "evidence_hint": item.evidence_hint,
            },
            "contract_article": {"label": article.label, "text": article.text},
        }
        result = self.client.complete_json(
            SYSTEM_PROMPT,
            json.dumps(payload, ensure_ascii=False, indent=2),
            VERDICT_SCHEMA,
        )
        verdict = result.get("verdict", ALTERED)
        if verdict not in (COMPLIANT, ALTERED):
            verdict = ALTERED
        return (
            verdict,
            str(result.get("evidence", "")),
            str(result.get("reason", "")),
            float(result.get("confidence", 0.5)),
        )


KANJI_RUN = re.compile(r"[\u4e00-\u9fff]{2,}")
# Temporal and structural phrases are not the subject of a requirement; they
# would otherwise make every deadline look like it contradicts every other one.
NON_TERMS = frozenset(
    {"日以内", "以内", "期間", "場合", "前項", "本条", "同項", "以上", "以下", "末日"}
)
# A term ending in one of these is a time phrase, not a subject: ``契約終了後``
# and ``5営業日`` say *when*, not *what*, so they cannot establish that two
# clauses are talking about the same obligation.
TEMPORAL_SUFFIX = frozenset("後前間日年月回時分")


def _kanji_runs(text: str) -> list[str]:
    folded = fold(text).replace("及び", "").replace("又は", "")
    return KANJI_RUN.findall(folded)


def shared_kanji_term(requirement: str, sentence: str, min_len: int = 4) -> str | None:
    """Longest shared kanji term, so a conflict is about the same subject.

    Two clauses that both say ``30日`` are not in conflict unless they are about
    the same thing; sharing a particle-laden string like ``日以内に委託`` is not
    evidence of that, sharing ``立入調査`` is.
    """
    requirement_kanji = "".join(_kanji_runs(requirement))
    best: str | None = None
    for run in _kanji_runs(sentence):
        for size in range(len(run), min_len - 1, -1):
            for start in range(len(run) - size + 1):
                piece = run[start : start + size]
                if piece in NON_TERMS or piece[-1] in TEMPORAL_SUFFIX:
                    continue
                if piece not in requirement_kanji:
                    continue
                if best is None or len(piece) > len(best):
                    best = piece
    return best


def detect_contradiction(
    item: ChecksheetItem,
    document: DocumentModel,
    aligned: Article,
    config: ReviewConfig,
) -> tuple[Article, Value, str] | None:
    """A second clause committing to a different value for the same requirement.

    Two guards, each of which a naive "find another number" rule fails: the
    conflicting sentence must be about the same subject (a shared kanji term),
    and the values must disagree within the same family.
    """
    required = by_family(extract_values(item.requirement))
    if not required:
        return None

    for article in document.articles:
        if article is aligned:
            continue
        for sentence, _, _ in article.sentences():
            if shared_kanji_term(item.requirement, sentence) is None:
                continue
            present = by_family(extract_values(sentence))
            for family, values in required.items():
                if family not in present:
                    continue
                if any(candidate in present[family] for candidate in values):
                    continue
                return article, present[family][0], sentence.strip()
    return None


def review_forward(
    document: DocumentModel,
    items: list[ChecksheetItem],
    judge: Judge | None = None,
    config: ReviewConfig | None = None,
) -> list[Finding]:
    config = config or ReviewConfig()
    if not config.boilerplate:
        config.boilerplate = compute_boilerplate([item.requirement for item in items])
    judge = judge or OfflineJudge(config)
    findings: list[Finding] = []

    for item in items:
        article, _ = align(item, document, config)
        if article is None:
            findings.append(
                Finding(
                    item_id=item.id,
                    verdict=MISSING,
                    article=None,
                    evidence="",
                    reason=f"{item.article}（{item.heading}）に対応する条項が契約に存在しない。",
                    confidence=0.85,
                    severity=item.severity,
                    category=item.category,
                    requirement=item.requirement,
                    anchor_hint=item.article,
                )
            )
            continue

        verdict, evidence, reason, confidence = judge.judge(item, article, document.preamble)

        if verdict == COMPLIANT:
            conflict = detect_contradiction(item, document, article, config)
            if conflict is not None:
                other, value, sentence = conflict
                findings.append(
                    Finding(
                        item_id=item.id,
                        verdict=CONTRADICTORY,
                        article=other.label,
                        evidence=sentence,
                        reason=(
                            f"{article.label}は"
                            f"「{_requirement_value(item) or '要求どおり'}」としているが、"
                            f"{other.label}は「{value.raw}」としており、"
                            "同一事項について矛盾している。"
                        ),
                        confidence=0.8,
                        severity=item.severity,
                        category=item.category,
                        requirement=item.requirement,
                        anchor_hint=sentence,
                    )
                )
                continue

        findings.append(
            Finding(
                item_id=item.id,
                verdict=verdict,
                article=article.label,
                evidence=evidence,
                reason=reason,
                confidence=confidence,
                severity=item.severity,
                category=item.category,
                requirement=item.requirement,
                anchor_hint=evidence,
            )
        )

    return findings


def _requirement_value(item: ChecksheetItem) -> str:
    values = extract_values(item.requirement)
    return values[0].raw if values else ""


# A sentence that creates an obligation carries one of these; a definition or a
# recital does not, and flagging those drowns the real gaps.
OBLIGATION_MARKERS = (
    "ものとする",
    "しなければならない",
    "とする",
    "ことができる",
    "禁止",
    "負う",
    "提出する",
    "支払う",
    "講ずる",
    "行う",
)

# Definitions describe what a word means; they never impose a duty, so a
# checksheet is not expected to cover them.
DEFINITIONAL = ("用語", "意義", "定義する")


def review_reverse(
    document: DocumentModel,
    items: list[ChecksheetItem],
    config: ReviewConfig | None = None,
) -> list[Observation]:
    """Obligations in the contract that no checksheet item asks about."""
    config = config or ReviewConfig()
    if not config.boilerplate:
        config.boilerplate = compute_boilerplate([item.requirement for item in items])
    observations: list[Observation] = []

    for article in document.articles:
        for sentence, _, _ in article.sentences():
            text = sentence.strip()
            if len(normalize(text)) < config.min_reverse_length:
                continue
            if not any(marker in text for marker in OBLIGATION_MARKERS):
                continue
            if any(marker in text for marker in DEFINITIONAL):
                continue
            best_item, best_score = None, 0.0
            for item in items:
                score = coverage(item.requirement, text, config.boilerplate)
                if score > best_score:
                    best_item, best_score = item.id, score
            if best_score < config.reverse_min:
                observations.append(
                    Observation(
                        article=article.label,
                        sentence=text,
                        best_item=best_item,
                        coverage=best_score,
                    )
                )
    return observations


def review_document(
    document: DocumentModel,
    items: list[ChecksheetItem],
    judge: Judge | None = None,
    config: ReviewConfig | None = None,
) -> ReviewResult:
    config = config or ReviewConfig()
    if not config.boilerplate:
        config.boilerplate = compute_boilerplate([item.requirement for item in items])
    judge = judge or OfflineJudge(config)
    findings = review_forward(document, items, judge, config)
    observations = review_reverse(document, items, config)
    return ReviewResult(
        document=document.path.name,
        findings=findings,
        observations=observations,
        judge=judge.name,
    )
