from __future__ import annotations

from types import SimpleNamespace

from jobs import tpa_format as fmt


def article(article_id: str, label: str, heading: str = "", text: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        article_id=article_id,
        label=label,
        clause_ref=label,
        article_heading=heading,
        combined_text=text,
    )


def item(
    item_no: str = "1",
    *,
    status: str = "FAIL",
    name: str = "秘密保持",
    findings: list[dict] | None = None,
    answers: list[dict] | None = None,
    articles: list[str] | None = None,
) -> dict:
    return {
        "item_no": item_no,
        "item_name": name,
        "importance": "必須",
        "status": status,
        "articles": articles or [],
        "answers": answers or [],
        "findings": findings or [],
    }


def finding(**overrides) -> dict:
    base = {
        "type": "Deviation",
        "article_id": "A01",
        "quote": "",
        "risk_level": "High",
        "issue": "指摘です。",
        "recommended_action": "対応をご検討ください。",
    }
    base.update(overrides)
    return base


def review(*items: dict, not_in_checksheet: list[dict] | None = None) -> dict:
    return {"items": list(items), "not_in_checksheet": not_in_checksheet or []}


def test_normalize_item_no_status_and_risk():
    assert fmt.normalize_item_no("#１２") == "12"
    assert fmt.normalize_item_no("No. 3") == "3"
    assert fmt.normalize_status("合格") == "PASS"
    assert fmt.normalize_status("weird") == "PARTIAL"
    assert fmt.normalize_risk("高") == "High"
    assert fmt.normalize_risk("") == "Medium"
    assert fmt.normalize_answer("はい") == "YES"


def test_merge_findings_keeps_one_per_article():
    merged = fmt.merge_findings(
        [
            finding(article_id="A01", type="Missing", risk_level="Low", issue="一つ目"),
            finding(article_id="A01", type="Deviation", risk_level="High", issue="二つ目"),
            finding(article_id="A02", risk_level="Medium", issue="別条項"),
        ]
    )
    assert len(merged) == 2
    first = merged[0]
    assert first["type"] == "Deviation"
    assert first["risk_level"] == "High"
    assert "一つ目" in first["issue"]
    assert "二つ目" in first["issue"]
    assert merged[1]["article_id"] == "A02"


def test_consistency_changes_pass_with_findings_and_adds_missing_finding():
    passed = item("1", status="PASS", findings=[finding()])
    failed = item(
        "2",
        status="FAIL",
        findings=[],
        answers=[
            {"q": "Q1", "answer": "NO", "article_id": "A02", "quote": "条文"},
        ],
        articles=["A02"],
    )
    data = review(passed, failed)
    adjustments = fmt.apply_consistency(data, "ja")
    assert data["items"][0]["status"] == "PARTIAL"
    assert data["items"][1]["status"] == "FAIL"
    added = data["items"][1]["findings"][0]
    assert added["risk_level"] == "Medium"
    assert added["article_id"] == "A02"
    assert "ご確認" in added["recommended_action"]
    assert len(adjustments) == 2


def test_place_quotes_exact_moved_not_found_and_short():
    articles = [
        article("A01", "第1条", text="甲は乙に秘密を保持させる。"),
        article("A02", "第2条", text="本契約の期間は１年間とする。"),
    ]
    exact = item("1", findings=[finding(article_id="A01", quote="秘密を保持")])
    moved = item("2", findings=[finding(article_id="A01", quote="期間は1年間")])
    missing = item("3", findings=[finding(article_id="A02", quote="存在しない文章です")])
    short = item("4", findings=[finding(article_id="A02", quote="甲")])
    data = review(exact, moved, missing, short)
    adjustments, unverified = fmt.place_quotes(data, articles, "ja")
    assert data["items"][0]["findings"][0]["article_id"] == "A01"
    assert data["items"][1]["findings"][0]["article_id"] == "A02"
    assert data["items"][2]["findings"][0]["article_id"] == "A02"
    assert data["items"][3]["findings"][0]["article_id"] == "A02"
    assert len(adjustments) == 1
    assert len(unverified) == 1


def test_soften_text_replaces_hard_orders_but_not_prescribed_or_quoted():
    softened = fmt.soften_text("第3条を削除してください。削除すべきです。")
    assert "削除してください" not in softened
    assert "削除すべき" not in softened
    assert "ご検討" in softened

    english = fmt.soften_text("Delete this clause. It must be deleted.")
    assert "Delete this clause" not in english
    assert "must be deleted" not in english

    prescribed = "削除してください。"
    assert fmt.soften_text(prescribed, protected=(prescribed,)) == prescribed
    quoted = "「削除してください」と記載されています。"
    assert fmt.soften_text(quoted) == quoted


def test_soften_text_does_not_produce_broken_grammar():
    result = fmt.soften_text("削除してください ではない")
    assert "ご検討ください ではない" not in result
    assert "削除してください" not in result


def test_cleanup_references_normalises_labels_and_protects_annex():
    labels = {
        "A09": "第9条",
        "A09_2": "第9条",
        "A12": "第12条",
        "U05": "第5条",
        "preamble": "前文",
    }
    text = "チエックシート item 3、Checksheet no. 4、A09、A09_2、Annex A12、preamble、U05 を確認。"
    cleaned = fmt.cleanup_references(text, labels=labels, lang="ja")
    assert "チエック" not in cleaned
    assert "チェックシート #3" in cleaned
    assert "チェックシート #4" in cleaned
    assert "Annex A12" in cleaned
    assert "A09" not in cleaned.replace("A09_2", "")
    assert "preamble" not in cleaned
    assert "U05" not in cleaned
    assert "前文" in cleaned


def test_format_article_comments_has_one_comment_per_relevant_article():
    articles = [
        article("preamble", "", text="前文です。"),
        article("A01", "第1条", "目的", text="甲は…"),
        article("A02", "第2条", "期間", text="期間は…"),
        article("A03", "第3条", "その他", text="その他…"),
    ]
    data = review(
        item(
            "1",
            status="FAIL",
            findings=[finding(article_id="A01", recommended_action="・一案\n・二案")],
        ),
        item("2", status="PASS", name="期間", articles=["A02"]),
        item("3", status="N/A", name="対象外項目", articles=["A03"]),
    )
    comments = fmt.format_article_comments(data, articles, lang="ja")
    assert set(comments) == {"A01", "A02", "A03"}
    first = comments["A01"]
    assert "🚨 【要確認】" in first
    assert "1. 相違 – チェックシート #1" in first
    assert "要件：秘密保持" in first
    assert "重要度：必須｜リスク：高｜項目の判定：不合格" in first
    assert "対応：\n・一案" in first
    assert "【評価済み項目】" in first
    assert comments["A02"].startswith("✅ 【適合】")
    assert comments["A03"].startswith("⚪ 【チェックシート対象外】")


def test_requirement_note_when_item_name_mentions_an_article():
    articles = [article("A01", "第1条", text="本文")]
    data = review(item("1", name="第3条の再委託", findings=[finding(article_id="A01")]))
    comments = fmt.format_article_comments(data, articles, lang="ja")
    assert "要件内の条項番号はチェックシートの条項番号です" in comments["A01"]


def test_coverage_comment_reports_missing_items_and_audit_status():
    articles = [article("A01", "第1条", text="本文")]
    data = review(
        item("1", status="FAIL", findings=[finding(article_id="A01")]),
        item("2", status="PASS", name="期間", articles=["A01"]),
    )
    text = fmt.build_coverage_comment(
        data,
        articles,
        lang="ja",
        audit_effective=False,
        still_missing=["4"],
        adjustments=["監査による修正: チェックシート #1"],
        unverified=["引用未確認: チェックシート #2"],
        reviewed_all=False,
    )
    assert "【レビュー結果の概要】" in text
    assert "条項数：1｜チェックシート項目数：2" in text
    assert "監査：無効" in text
    assert "未レビューの項目があります: #4" in text
    assert "すべてのチェックシート項目がレビュー済み" not in text
    assert "監査による修正" in text
    assert "引用未確認" in text
    assert "チェックシート #1 秘密保持：不合格" in text


def test_coverage_comment_claims_all_reviewed_only_when_true():
    articles = [article("A01", "第1条", text="本文")]
    data = review(item("1", status="PASS", name="期間", articles=["A01"]))
    text = fmt.build_coverage_comment(
        data,
        articles,
        lang="ja",
        audit_effective=True,
        still_missing=[],
        adjustments=[],
        unverified=[],
        reviewed_all=True,
    )
    assert "すべてのチェックシート項目がレビュー済み" in text
    assert "監査：有効" in text
