"""Deterministic post-processing and comment rendering for Job B.

The LLM owns legal judgement only. Normalisation, merging, consistency checks,
quote placement, wording safety nets, reference clean-up and all comment text
are computed here so they can be unit-tested without a model.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

VALID_STATUSES = ("PASS", "FAIL", "PARTIAL", "N/A")
RISK_ORDER = {"High": 3, "Medium": 2, "Low": 1}
CHECK_PREFIX = {"ja": "チェックシート", "en": "Checksheet"}
CLAUSE_IN_TEXT = re.compile(
    r"第\s*[0-9０-９一二三四五六七八九十百千]+\s*条|(?:ARTICLE|Article|article)\s+\d+"
)


def lang_code(review_language: str) -> str:
    return "ja" if (review_language or "").lower().startswith(("jap", "ja")) else "en"


def _loc(lang: str, ja: str, en: str) -> str:
    return ja if lang == "ja" else en


def checksheet_ref(item_no: str, lang: str) -> str:
    return f"{CHECK_PREFIX[lang]} #{item_no}"


# --------------------------------------------------------------------------
# Normalisation
# --------------------------------------------------------------------------
def normalize_item_no(value: object) -> str:
    """NFKC, trim, and strip a leading ``#`` / ``No.`` from a printed item number."""
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    text = re.sub(r"^#\s*", "", text)
    text = re.sub(r"(?i)^(?:no\.?|number|項目)\s*", "", text)
    return text.strip().rstrip(".")


def normalize_status(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip().upper()
    aliases = {
        "PASS": "PASS",
        "PASSED": "PASS",
        "合格": "PASS",
        "適合": "PASS",
        "FAIL": "FAIL",
        "FAILED": "FAIL",
        "不合格": "FAIL",
        "不適合": "FAIL",
        "PARTIAL": "PARTIAL",
        "PARTIALLY MET": "PARTIAL",
        "一部充足": "PARTIAL",
        "N/A": "N/A",
        "NA": "N/A",
        "NOT APPLICABLE": "N/A",
        "対象外": "N/A",
    }
    return aliases.get(text, "PARTIAL")


def normalize_risk(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    if text in {"high", "高", "高リスク"}:
        return "High"
    if text in {"low", "低", "低リスク"}:
        return "Low"
    if text in {"medium", "med", "中", "中リスク"}:
        return "Medium"
    return "Medium"


def normalize_answer(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip().upper()
    if text in {"YES", "Y", "はい"}:
        return "YES"
    if text in {"NO", "N", "いいえ"}:
        return "NO"
    if text in {"PARTIAL", "一部"}:
        return "PARTIAL"
    return "N/A"


def normalize_finding_type(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    return "Missing" if "missing" in text or "欠落" in text else "Deviation"


def normalize_article_id(value: object) -> str:
    return str(value or "").strip()


def _normalize_answer_entry(answer: dict) -> dict:
    return {
        "q": str(answer.get("q") or "").strip(),
        "answer": normalize_answer(answer.get("answer")),
        "article_id": normalize_article_id(answer.get("article_id")),
        "quote": str(answer.get("quote") or "").strip(),
    }


def _normalize_finding(finding: dict, *, default_type: str = "Deviation") -> dict:
    raw_type = finding.get("type")
    return {
        "type": normalize_finding_type(raw_type if raw_type else default_type),
        "article_id": normalize_article_id(finding.get("article_id")),
        "quote": str(finding.get("quote") or "").strip(),
        "risk_level": normalize_risk(finding.get("risk_level")),
        "issue": str(finding.get("issue") or "").strip(),
        "recommended_action": str(finding.get("recommended_action") or "").strip(),
    }


def merge_findings(findings: list[dict]) -> list[dict]:
    """Merge findings per article: one finding per (item, article)."""
    merged: list[dict] = []
    index_by_article: dict[str, int] = {}
    for finding in findings:
        article_id = finding.get("article_id", "")
        if article_id not in index_by_article:
            index_by_article[article_id] = len(merged)
            merged.append(dict(finding))
            continue
        existing = merged[index_by_article[article_id]]
        if existing.get("type") != "Missing" or finding.get("type") != "Missing":
            existing["type"] = "Deviation"
        if RISK_ORDER[finding["risk_level"]] > RISK_ORDER[existing["risk_level"]]:
            existing["risk_level"] = finding["risk_level"]
        existing["issue"] = _join_unique(existing.get("issue", ""), finding.get("issue", ""))
        existing["recommended_action"] = _join_unique(
            existing.get("recommended_action", ""), finding.get("recommended_action", "")
        )
        if not existing.get("quote") and finding.get("quote"):
            existing["quote"] = finding["quote"]
    return merged


def _join_unique(first: str, second: str) -> str:
    first = (first or "").strip()
    second = (second or "").strip()
    if not second or second in first:
        return first
    if not first:
        return second
    return f"・{first}・{second}".replace("・・", "・")


def normalize_item(raw: dict) -> dict:
    answers = [_normalize_answer_entry(a) for a in raw.get("answers") or [] if isinstance(a, dict)]
    findings = [_normalize_finding(f) for f in raw.get("findings") or [] if isinstance(f, dict)]
    findings = merge_findings(findings)
    articles = [str(a).strip() for a in raw.get("articles") or [] if str(a).strip()]
    for entry in [*answers, *findings]:
        article_id = entry.get("article_id", "")
        if article_id and article_id not in articles:
            articles.append(article_id)
    return {
        "item_no": normalize_item_no(raw.get("item_no")),
        "item_name": str(raw.get("item_name") or "").strip(),
        "importance": str(raw.get("importance") or "").strip(),
        "status": normalize_status(raw.get("status")),
        "articles": articles,
        "answers": answers,
        "findings": findings,
    }


def normalize_not_in_checksheet(items: object) -> list[dict]:
    result = []
    if not isinstance(items, list):
        return result
    for raw in items:
        if not isinstance(raw, dict):
            continue
        result.append(
            {
                "article_id": normalize_article_id(raw.get("article_id")),
                "quote": str(raw.get("quote") or "").strip(),
                "risk_level": normalize_risk(raw.get("risk_level")),
                "issue": str(raw.get("issue") or "").strip(),
                "recommended_action": str(raw.get("recommended_action") or "").strip(),
            }
        )
    return result


def normalize_review(raw: dict) -> dict:
    items = [normalize_item(item) for item in raw.get("items") or [] if isinstance(item, dict)]
    return {
        "items": items,
        "not_in_checksheet": normalize_not_in_checksheet(raw.get("not_in_checksheet")),
    }


# --------------------------------------------------------------------------
# Consistency and quote placement
# --------------------------------------------------------------------------
def apply_consistency(review: dict, lang: str) -> list[str]:
    """Enforce status/finding consistency; returns human-readable adjustments."""
    adjustments: list[str] = []
    for item in review.get("items", []):
        status = item["status"]
        findings = item["findings"]
        item_no = item["item_no"]
        if status in ("PASS", "N/A") and findings:
            item["status"] = "PARTIAL"
            adjustments.append(
                _loc(
                    lang,
                    f"一貫性チェック: {checksheet_ref(item_no, lang)} は判定 {status} でしたが指摘があるため一部充足に変更しました。",
                    f"Consistency check: {checksheet_ref(item_no, lang)} was {status} with findings; changed to PARTIAL.",
                )
            )
        elif status in ("FAIL", "PARTIAL") and not findings:
            unmet = [a for a in item["answers"] if a["answer"] in ("NO", "PARTIAL")]
            source = unmet[0] if unmet else (item["answers"][0] if item["answers"] else None)
            article_id = ""
            quote = ""
            if source:
                article_id = source.get("article_id", "")
                quote = source.get("quote", "")
            if not article_id and item.get("articles"):
                article_id = item["articles"][0]
            name = item.get("item_name", "")
            item["findings"].append(
                {
                    "type": "Deviation",
                    "article_id": article_id,
                    "quote": quote,
                    "risk_level": "Medium",
                    "issue": _loc(
                        lang,
                        f"{checksheet_ref(item_no, lang)}「{name}」の要件を満たしていない回答があります。",
                        f"Answers for {checksheet_ref(item_no, lang)} ({name}) do not meet the requirement.",
                    ),
                    "recommended_action": _loc(
                        lang,
                        "内容をご確認のうえ、対応をご検討ください。",
                        "Please review the point and consider addressing it.",
                    ),
                }
            )
            adjustments.append(
                _loc(
                    lang,
                    f"一貫性チェック: {checksheet_ref(item_no, lang)} は判定 {status} ですが指摘がなかったため、指摘を追加しました。",
                    f"Consistency check: {checksheet_ref(item_no, lang)} was {status} with no finding; a finding was added.",
                )
            )
    return adjustments


def squash(text: str) -> str:
    """NFKC-fold and remove all whitespace for quote matching."""
    return "".join(char for char in unicodedata.normalize("NFKC", text or "") if not char.isspace())


def place_quotes(review: dict, articles: list, lang: str) -> tuple[list[str], list[str]]:
    """Relocate quotes to the first article that contains them.

    Returns ``(adjustments, unverified)``. Quotes shorter than 6 squashed
    characters are not relocated.
    """
    squashed = [(article.article_id, squash(article.combined_text)) for article in articles]
    adjustments: list[str] = []
    unverified: list[str] = []

    def relocate(entry: dict, item_no: str, kind: str) -> None:
        quote = entry.get("quote", "")
        needle = squash(quote)
        if not needle:
            return
        claimed = entry.get("article_id", "")
        if len(needle) < 6:
            return
        for article_id, text in squashed:
            if article_id == claimed and needle in text:
                return
        found = next((article_id for article_id, text in squashed if needle in text), None)
        if found is not None:
            if found != claimed:
                entry["article_id"] = found
                adjustments.append(
                    _loc(
                        lang,
                        f"引用の配置: {checksheet_ref(item_no, lang)} の{kind}の引用を {claimed or '未設定'} から {found} に移動しました。",
                        f"Quote placement: moved a {kind} quote for {checksheet_ref(item_no, lang)} from {claimed or 'unset'} to {found}.",
                    )
                )
            return
        unverified.append(
            _loc(
                lang,
                f"引用未確認: {checksheet_ref(item_no, lang)} の引用が{claimed or '該当条項'}に見つかりませんでした。",
                f"Quote not verified: a quote for {checksheet_ref(item_no, lang)} was not found in {claimed or 'the claimed article'}.",
            )
        )

    for item in review.get("items", []):
        item_no = item["item_no"]
        for finding in item.get("findings", []):
            relocate(finding, item_no, "指摘" if lang == "ja" else "finding")
        for answer in item.get("answers", []):
            relocate(answer, item_no, "回答" if lang == "ja" else "answer")
        article_ids: list[str] = []
        for entry in [*item.get("answers", []), *item.get("findings", [])]:
            article_id = entry.get("article_id", "")
            if article_id and article_id not in article_ids:
                article_ids.append(article_id)
        if article_ids:
            item["articles"] = article_ids
    return adjustments, unverified


# --------------------------------------------------------------------------
# Wording safety nets and reference clean-up
# --------------------------------------------------------------------------
_HARD_JA = [
    (re.compile(r"削除しなければならない"), "削除についてご検討いただく必要があると考えます"),
    (re.compile(r"削除すべき(?:です)?"), "削除についてご検討いただくのが望ましいと考えます"),
    (re.compile(r"削除してください(?:\s*ではない)?"), "削除についてご検討ください。"),
]
_HARD_EN = [
    (re.compile(r"\bmust\s+be\s+deleted\b", re.IGNORECASE), "should be considered for revision"),
    (re.compile(r"\bshall\s+be\s+deleted\b", re.IGNORECASE), "should be considered for revision"),
    (
        re.compile(r"\bDelete\s+(?:this\s+)?clause\b", re.IGNORECASE),
        "Consider revising this clause",
    ),
    (
        re.compile(r"\bRemove\s+(?:this\s+)?clause\b", re.IGNORECASE),
        "Consider revising this clause",
    ),
]

SENTENCE_SPLIT = re.compile(r"[^。．\.\!\?！？\n]+(?:[。．\.\!\?！？\n]+|$)")


def _inside_quotes(text: str, position: int) -> bool:
    """True when ``position`` falls inside 「…」 or straight double quotes."""
    before = text[:position]
    if before.count("「") > before.count("」"):
        return True
    return before.count('"') % 2 == 1


def _soften_sentence(sentence: str, protected: tuple[str, ...]) -> str:
    if any(fragment and fragment in sentence for fragment in protected):
        return sentence

    def protected_match(pattern: re.Pattern, text: str) -> re.Match | None:
        for match in pattern.finditer(text):
            if not _inside_quotes(text, match.start()):
                return match
        return None

    result = sentence
    for pattern, replacement in _HARD_JA + _HARD_EN:
        while True:
            match = protected_match(pattern, result)
            if match is None:
                break
            new = match.group(0)[:1].isupper() and replacement[:1].lower() or replacement
            if new[:1].isupper() and not match.group(0)[:1].isupper():
                new = new[:1].lower() + new[1:]
            result = result[: match.start()] + new + result[match.end() :]
    result = re.sub(r"(ご検討ください。)\s*ではない", r"\1", result)
    result = re.sub(r"。{2,}", "。", result)
    return result


def soften_text(text: str, protected: Iterable[str] = ()) -> str:
    """Replace residual hard deletion orders with negotiation-style wording.

    Sentences containing protected strings (prescribed checksheet wording) or
    hard orders inside quotation marks are left untouched.
    """
    if not text:
        return text
    fragments = tuple(fragment for fragment in protected if fragment)
    parts = SENTENCE_SPLIT.findall(text)
    if not parts:
        return text
    return "".join(_soften_sentence(part, fragments) for part in parts)


def cleanup_references(
    text: str,
    *,
    labels: dict[str, str],
    lang: str,
    preamble_label: str | None = None,
) -> str:
    """Normalise checksheet references and remove leaked internal article ids.

    ``labels`` maps known article ids (``A09``, ``A09_2``, ``U03``, ``preamble``)
    to their human citation. Whole-token matching ensures text like
    ``Annex A12`` is not rewritten.
    """
    if not text:
        return text
    cleaned = text.replace("チエック", "チェック")
    cleaned = re.sub(
        r"(?i)\bchecksheet\s+#?\s*(\d+)", lambda m: f"Checksheet #{m.group(1)}", cleaned
    )
    cleaned = re.sub(
        r"(?i)(?:checksheet|チェックシート)\s*(?:item|項目|no\.?|番号|number)?\s*#?\s*(\d+)",
        lambda m: checksheet_ref(m.group(1), lang),
        cleaned,
    )
    cleaned = re.sub(
        r"(?i)\bchecksheet\s*#?\s*(\d+)",
        lambda m: checksheet_ref(m.group(1), lang),
        cleaned,
    )

    for article_id, label in labels.items():
        cleaned = _replace_article_id(cleaned, article_id, label, lang, preamble_label)
    return cleaned


def _replace_article_id(
    text: str,
    article_id: str,
    label: str,
    lang: str,
    preamble_label: str | None,
) -> str:
    pattern = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(article_id) + r"(?![A-Za-z0-9_])")

    def replace(match: re.Match) -> str:
        prefix = text[: match.start()]
        lowered = prefix.lower().rstrip()
        if lowered.endswith("annex") or prefix.endswith("別紙"):
            return match.group(0)
        if article_id == "preamble":
            if preamble_label:
                return preamble_label
            return _loc(lang, "前文", "Preamble")
        return label

    return pattern.sub(replace, text)


# --------------------------------------------------------------------------
# Comment rendering
# --------------------------------------------------------------------------
STATUS_LABELS = {
    "ja": {"PASS": "合格", "FAIL": "不合格", "PARTIAL": "一部充足", "N/A": "対象外"},
    "en": {"PASS": "Passed", "FAIL": "Failed", "PARTIAL": "Partially met", "N/A": "N/A"},
}
RISK_LABELS = {
    "ja": {"High": "高", "Medium": "中", "Low": "低"},
    "en": {"High": "High", "Medium": "Medium", "Low": "Low"},
}
TYPE_LABELS = {
    "ja": {"Deviation": "相違", "Missing": "TPAに欠落", "NotInChecksheet": "チェックシート外"},
    "en": {
        "Deviation": "Deviation",
        "Missing": "Missing in TPA",
        "NotInChecksheet": "Not in Checksheet",
    },
}
TAGS = {
    "ja": {
        "review": "🚨 【要確認】",
        "low": "🟡 【低リスク】",
        "ok": "✅ 【適合】",
        "out": "⚪ 【チェックシート対象外】",
    },
    "en": {
        "review": "🚨 【Need Review】",
        "low": "🟡 【Low Risk】",
        "ok": "✅ 【Compliant】",
        "out": "⚪ 【Not Covered by Checksheet】",
    },
}


def top_risk(findings: list[dict]) -> str | None:
    if not findings:
        return None
    return max(findings, key=lambda f: RISK_ORDER.get(f.get("risk_level", "Medium"), 2))[
        "risk_level"
    ]


def article_display_label(article, lang: str) -> str:
    if getattr(article, "article_id", "") == "preamble":
        return _loc(lang, "前文", "Preamble")
    label = getattr(article, "label", "") or getattr(article, "clause_ref", "")
    if label:
        return label
    heading = getattr(article, "article_heading", "")
    if heading:
        return heading
    return _loc(lang, "該当条項", "the relevant article")


def _requirement_line(item: dict, lang: str) -> str:
    name = item.get("item_name", "")
    note = ""
    if CLAUSE_IN_TEXT.search(name):
        note = _loc(
            lang,
            "（要件内の条項番号はチェックシートの条項番号です）",
            " (article numbers in the requirement refer to checksheet numbering)",
        )
    prefix = _loc(lang, "要件：", "Requirement: ")
    return f"{prefix}{name}{note}"


def _meta_line(item: dict, finding: dict, lang: str) -> str:
    importance = item.get("importance") or "—"
    risk = RISK_LABELS[lang][finding.get("risk_level", "Medium")]
    status = STATUS_LABELS[lang][item.get("status", "PARTIAL")]
    if lang == "ja":
        return f"重要度：{importance}｜リスク：{risk}｜項目の判定：{status}"
    return f"Importance: {importance} | Risk: {risk} | Item result: {status}"


def _is_bullet_list(text: str) -> bool:
    stripped = (text or "").strip()
    return stripped.startswith(("・", "- ")) or "\n・" in stripped


def format_finding_block(item: dict, finding: dict, number: int, lang: str) -> list[str]:
    label = TYPE_LABELS[lang][finding.get("type", "Deviation")]
    lines = [
        f"{number}. {label} – {checksheet_ref(item['item_no'], lang)}",
        _requirement_line(item, lang),
        _meta_line(item, finding, lang),
    ]
    issue_label = _loc(lang, "指摘：", "Issue: ")
    lines.append(f"{issue_label}{finding.get('issue', '')}")
    action = finding.get("recommended_action", "")
    action_label = "対応：" if lang == "ja" else "Action: "
    if _is_bullet_list(action):
        lines.append(action_label.rstrip())
        lines.append(action)
    else:
        lines.append(f"{action_label}{action}")
    return lines


def _evaluated_block(entries: list[tuple[dict, str | None]], lang: str) -> list[str]:
    if not entries:
        return []
    header = _loc(lang, "【評価済み項目】", "Evaluated items:")
    lines = [header]
    for item, annotation in entries:
        status = STATUS_LABELS[lang][item.get("status", "PARTIAL")]
        line = f"・{checksheet_ref(item['item_no'], lang)} {item.get('item_name', '')}：{status}"
        if lang == "en":
            line = (
                f"- {checksheet_ref(item['item_no'], lang)} {item.get('item_name', '')}: {status}"
            )
        if annotation:
            line = f"{line}{annotation}"
        lines.append(line)
    return lines


def format_article_comments(review: dict, articles: list, *, lang: str) -> dict[str, str]:
    """One comment per article that needs one (finding, evaluated or uncovered)."""
    labels = {article.article_id: article_display_label(article, lang) for article in articles}
    article_order = [article.article_id for article in articles]
    article_ids = set(article_order)

    findings_by_article: dict[str, list[tuple[dict, dict]]] = {aid: [] for aid in article_order}
    for item in review.get("items", []):
        for finding in item.get("findings", []):
            aid = finding.get("article_id", "")
            if aid in article_ids:
                findings_by_article[aid].append((item, finding))

    evaluated_by_article: dict[str, list[tuple[dict, str | None]]] = {
        aid: [] for aid in article_order
    }
    for item in review.get("items", []):
        if item.get("status") == "N/A":
            continue
        related: list[str] = []
        for candidate in [
            *item.get("articles", []),
            *[a.get("article_id", "") for a in item.get("answers", [])],
            *[f.get("article_id", "") for f in item.get("findings", [])],
        ]:
            if candidate in article_ids and candidate not in related:
                related.append(candidate)
        for aid in related:
            annotation = None
            if item.get("status") in ("FAIL", "PARTIAL") and item.get("findings"):
                finding_articles = [
                    f.get("article_id", "")
                    for f in item["findings"]
                    if f.get("article_id", "") in article_ids
                ]
                if finding_articles and aid not in finding_articles:
                    other = labels.get(finding_articles[0], finding_articles[0])
                    annotation = (
                        f"（{other}で指摘）" if lang == "ja" else f" (raised under {other})"
                    )
                elif not finding_articles:
                    annotation = (
                        "（文書全体コメント参照）"
                        if lang == "ja"
                        else " (see the document-wide comment)"
                    )
            evaluated_by_article[aid].append((item, annotation))

    comments: dict[str, str] = {}
    for aid in article_order:
        findings = findings_by_article[aid]
        evaluated = evaluated_by_article[aid]
        if findings:
            findings_sorted = sorted(
                findings,
                key=lambda pair: RISK_ORDER.get(pair[1].get("risk_level", "Medium"), 2),
                reverse=True,
            )
            top = top_risk([finding for _, finding in findings_sorted])
            tag = TAGS[lang]["low"] if top == "Low" else TAGS[lang]["review"]
            lines = [tag]
            for number, (item, finding) in enumerate(findings_sorted, start=1):
                lines.append("")
                lines.extend(format_finding_block(item, finding, number, lang))
            if evaluated:
                lines.append("")
                lines.extend(_evaluated_block(evaluated, lang))
            comments[aid] = "\n".join(lines)
        elif aid == "preamble":
            continue
        elif evaluated:
            lines = [TAGS[lang]["ok"], ""]
            lines.extend(_evaluated_block(evaluated, lang))
            comments[aid] = "\n".join(lines)
        else:
            lines = [
                TAGS[lang]["out"],
                _loc(lang, "チェックシートの対象外の条項です。", "Not covered by the checksheet."),
            ]
            comments[aid] = "\n".join(lines)
    return comments


def build_coverage_comment(
    review: dict,
    articles: list,
    *,
    lang: str,
    audit_effective: bool,
    still_missing: list[str],
    adjustments: list[str],
    unverified: list[str],
    reviewed_all: bool,
) -> str:
    """The document-wide summary comment placed on the last paragraph."""
    labels = {article.article_id: article_display_label(article, lang) for article in articles}
    article_ids = set(labels)
    items = review.get("items", [])
    not_in_checksheet = review.get("not_in_checksheet", [])
    lines: list[str] = [_loc(lang, "【レビュー結果の概要】", "Review summary")]

    priority_items = [
        item
        for item in items
        if item.get("status") in ("FAIL", "PARTIAL")
        and top_risk(item.get("findings", [])) == "High"
    ]
    if priority_items:
        lines.append("")
        lines.append(_loc(lang, "■ 優先確認項目（高リスク）", "■ Priority items (High risk)"))
        for item in priority_items:
            status = STATUS_LABELS[lang][item["status"]]
            lines.append(
                f"・{checksheet_ref(item['item_no'], lang)} {item.get('item_name', '')}：{status}"
            )

    unplaced = []
    for item in items:
        for finding in item.get("findings", []):
            if finding.get("article_id", "") not in article_ids:
                unplaced.append((item, finding))
    if unplaced:
        lines.append("")
        lines.append(_loc(lang, "■ 文書全体に関する指摘", "■ Document-wide findings"))
        for item, finding in unplaced:
            risk = RISK_LABELS[lang][finding.get("risk_level", "Medium")]
            lines.append(
                f"・{checksheet_ref(item['item_no'], lang)} {item.get('item_name', '')}"
                f"（{_loc(lang, 'リスク', 'risk')}：{risk}）：{finding.get('issue', '')}"
            )

    if not_in_checksheet:
        lines.append("")
        lines.append(
            _loc(lang, "■ チェックシート外の条項", "■ Provisions not covered by the checksheet")
        )
        for entry in not_in_checksheet:
            label = labels.get(entry.get("article_id", ""), entry.get("article_id", ""))
            risk = RISK_LABELS[lang][entry.get("risk_level", "Medium")]
            lines.append(
                f"・{label}（{_loc(lang, 'リスク', 'risk')}：{risk}）：{entry.get('issue', '')}"
            )

    article_count = sum(1 for article in articles if article.article_id != "preamble")
    status_counts = {key: 0 for key in VALID_STATUSES}
    for item in items:
        status_counts[item.get("status", "PARTIAL")] += 1
    type_counts = {"Deviation": 0, "Missing": 0, "NotInChecksheet": len(not_in_checksheet)}
    risk_counts = {"High": 0, "Medium": 0, "Low": 0}
    for item in items:
        for finding in item.get("findings", []):
            type_counts[finding.get("type", "Deviation")] += 1
            risk_counts[finding.get("risk_level", "Medium")] += 1
    for entry in not_in_checksheet:
        risk_counts[entry.get("risk_level", "Medium")] += 1

    lines.append("")
    lines.append(
        _loc(
            lang,
            f"条項数：{article_count}｜チェックシート項目数：{len(items)}",
            f"Articles: {article_count} | Checksheet items: {len(items)}",
        )
    )
    lines.append(
        _loc(
            lang,
            f"項目の判定：合格 {status_counts['PASS']}｜不合格 {status_counts['FAIL']}｜"
            f"一部充足 {status_counts['PARTIAL']}｜対象外 {status_counts['N/A']}",
            f"Item results: Passed {status_counts['PASS']} | Failed {status_counts['FAIL']} | "
            f"Partially met {status_counts['PARTIAL']} | N/A {status_counts['N/A']}",
        )
    )
    lines.append(
        _loc(
            lang,
            f"指摘の種類：相違 {type_counts['Deviation']}｜TPAに欠落 {type_counts['Missing']}｜"
            f"チェックシート外 {type_counts['NotInChecksheet']}",
            f"Findings by type: Deviation {type_counts['Deviation']} | Missing in TPA "
            f"{type_counts['Missing']} | Not in Checksheet {type_counts['NotInChecksheet']}",
        )
    )
    lines.append(
        _loc(
            lang,
            f"指摘のリスク：高 {risk_counts['High']}｜中 {risk_counts['Medium']}｜低 {risk_counts['Low']}",
            f"Findings by risk: High {risk_counts['High']} | Medium {risk_counts['Medium']} | "
            f"Low {risk_counts['Low']}",
        )
    )

    lines.append("")
    lines.append(
        _loc(
            lang,
            f"監査：{'有効' if audit_effective else '無効（監査が機能しませんでした）'}",
            f"Audit: {'effective' if audit_effective else 'ineffective (the audit returned no usable data)'}",
        )
    )
    if adjustments:
        lines.append(_loc(lang, "■ 調整内容", "■ Adjustments"))
        lines.extend(f"・{entry}" if lang == "ja" else f"- {entry}" for entry in adjustments)
    if unverified:
        lines.append(_loc(lang, "■ 引用未確認", "■ Unverified quotes"))
        lines.extend(f"・{entry}" if lang == "ja" else f"- {entry}" for entry in unverified)

    lines.append("")
    lines.append(_loc(lang, "■ 項目ごとの結果", "■ Item results"))
    for item in items:
        status = STATUS_LABELS[lang][item["status"]]
        raised: list[str] = []
        for finding in item.get("findings", []):
            aid = finding.get("article_id", "")
            label = labels.get(aid, _loc(lang, "文書全体", "document-wide"))
            if label not in raised:
                raised.append(label)
        where = "、".join(raised) if raised else _loc(lang, "指摘なし", "none")
        lines.append(
            f"・{checksheet_ref(item['item_no'], lang)} {item.get('item_name', '')}：{status} → {where}"
            if lang == "ja"
            else f"- {checksheet_ref(item['item_no'], lang)} {item.get('item_name', '')}: {status} -> {where}"
        )

    lines.append("")
    if still_missing:
        missing = ", ".join(still_missing)
        lines.append(
            _loc(
                lang,
                f"未レビューの項目があります: #{missing}",
                f"Some checksheet items were not reviewed: #{missing}",
            )
        )
    elif reviewed_all:
        lines.append(
            _loc(
                lang,
                "すべてのチェックシート項目がレビュー済みであることを確認しました。",
                "All checksheet items were confirmed as reviewed.",
            )
        )
    else:
        lines.append(
            _loc(
                lang,
                "完全性を確認できませんでした（チェックシート項目番号を取得できませんでした）。",
                "Completeness could not be confirmed (checksheet item numbers were unavailable).",
            )
        )
    if not audit_effective:
        lines.append(
            _loc(
                lang,
                "監査が有効に機能しなかったため、結果は初回レビューのままです。",
                "The audit was ineffective, so the first-pass review was kept.",
            )
        )
    return "\n".join(lines)
