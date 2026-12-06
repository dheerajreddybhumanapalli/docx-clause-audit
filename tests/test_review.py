from __future__ import annotations

from pathlib import Path

import pytest

from clause_audit.docmodel import parse_document
from clause_audit.extract import ChecksheetItem, extract_checksheet
from clause_audit.review import (
    ALTERED,
    COMPLIANT,
    CONTRADICTORY,
    MISSING,
    LLMJudge,
    OfflineJudge,
    ReviewConfig,
    align,
    bigrams,
    compute_boilerplate,
    coverage,
    review_document,
    review_forward,
    review_reverse,
    shared_kanji_term,
)
from clause_audit.values import extract_values

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.fixture(scope="module")
def items() -> list[ChecksheetItem]:
    return extract_checksheet(FIXTURES / "checksheet-75.docx").items


@pytest.fixture(scope="module")
def config(items) -> ReviewConfig:
    cfg = ReviewConfig()
    cfg.boilerplate = compute_boilerplate([item.requirement for item in items])
    return cfg


@pytest.fixture(scope="module")
def tpa01():
    return parse_document(FIXTURES / "tpa-01.docx")


def test_alignment_finds_the_right_article(items, config, tpa01) -> None:
    """Every item whose clause exists must land on the article with that heading."""
    absent = {"CS-055", "CS-056", "CS-057"}  # tpa-01 has no liability cap
    for item in items:
        article, _ = align(item, tpa01, config)
        if item.id in absent:
            assert article is None, item.id
            continue
        assert article is not None, item.id
        assert item.heading in article.heading or article.heading in item.heading, (
            item.id,
            item.heading,
            article.heading,
        )


def test_value_deviation_is_altered(items, tpa01, config) -> None:
    findings = {f.item_id: f for f in review_forward(tpa01, items, config=config)}
    assert findings["CS-019"].verdict == ALTERED  # 翌々月末日 instead of 翌月末日
    assert "翌々月末日" in findings["CS-019"].reason
    assert "翌々月末日" in findings["CS-019"].evidence


def test_absent_clause_is_missing(items, tpa01, config) -> None:
    findings = {f.item_id: f for f in review_forward(tpa01, items, config=config)}
    assert findings["CS-055"].verdict == MISSING
    assert findings["CS-055"].article is None


def test_internal_conflict_is_contradictory(items, tpa01, config) -> None:
    findings = {f.item_id: f for f in review_forward(tpa01, items, config=config)}
    assert findings["CS-046"].verdict == CONTRADICTORY
    assert "第18条" in findings["CS-046"].reason


def test_compliant_item_quotes_its_clause(items, tpa01, config) -> None:
    findings = {f.item_id: f for f in review_forward(tpa01, items, config=config)}
    finding = findings["CS-015"] if findings["CS-015"].verdict != COMPLIANT else findings["CS-017"]
    assert finding.evidence  # a comment needs a sentence to quote


def test_reverse_review_surfaces_unchecked_obligations(items, tpa01, config) -> None:
    observations = review_reverse(tpa01, items, config)
    assert len(observations) == 1
    assert "更新" in observations[0].sentence


def test_reverse_review_ignores_definitions(items, config) -> None:
    document = parse_document(FIXTURES / "tpa-02.docx")
    observations = review_reverse(document, items, config)
    assert all("用語" not in o.sentence and "意義" not in o.sentence for o in observations)


def test_content_bigrams_drop_grammar() -> None:
    grams = bigrams("定められていること")
    assert "こと" not in grams
    assert "られ" not in grams


def test_coverage_ignores_boilerplate() -> None:
    boilerplate = frozenset({"定め", "られ"})
    assert coverage("保存することが定められていること", "保存する", boilerplate) > 0.5


def test_shared_kanji_term_rejects_temporal_phrases() -> None:
    assert (
        shared_kanji_term("帳簿及び記録を5年間保存すること", "帳簿及び記録を3年間保存する")
        == "帳簿記録"
    )
    assert (
        shared_kanji_term("契約終了後90日以内に引き継ぐこと", "30日以内に委託者へ通知する") is None
    )


def test_time_units_are_comparable() -> None:
    hours = extract_values("72時間以内に通知する")[0]
    business_days = extract_values("5営業日以内に通知する")[0]
    assert hours.family == business_days.family
    assert hours != business_days


def test_frequency_vocabulary_is_normalised() -> None:
    quarterly = extract_values("四半期ごとに実施する")[0]
    four_times = extract_values("年4回実施する")[0]
    assert quarterly == four_times


class FakeClient:
    def __init__(self, response: dict) -> None:
        self.response = response
        self.calls = 0

    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        self.calls += 1
        assert "verdict" in schema["required"]
        assert "requirement" in user
        return self.response


def test_llm_judge_parses_a_strict_response(items, tpa01) -> None:
    client = FakeClient(
        {
            "verdict": "compliant",
            "evidence": "第5条の本文",
            "reason": "満たしている",
            "confidence": 0.9,
        }
    )
    judge = LLMJudge(client)
    verdict, evidence, reason, confidence = judge.judge(items[14], tpa01.article(5))
    assert (verdict, evidence, reason) == (COMPLIANT, "第5条の本文", "満たしている")
    assert confidence == 0.9
    assert client.calls == 1


def test_llm_judge_refuses_unknown_verdicts(items, tpa01) -> None:
    client = FakeClient({"verdict": "missing", "evidence": "", "reason": "", "confidence": 0.1})
    verdict, *_ = LLMJudge(client).judge(items[14], tpa01.article(5))
    assert verdict == ALTERED  # conservative fallback: never silently "compliant"


def test_full_review_runs_offline(items, config) -> None:
    result = review_document(parse_document(FIXTURES / "tpa-03.docx"), items, config=config)
    assert result.judge == "offline"
    assert len(result.findings) == 75
    assert result.defects
    assert all(f.reason for f in result.findings)


def test_offline_judge_is_deterministic(items, tpa01, config) -> None:
    judge = OfflineJudge(config)
    first = [judge.judge(item, tpa01.article(5)) for item in items[:5]]
    second = [judge.judge(item, tpa01.article(5)) for item in items[:5]]
    assert first == second
