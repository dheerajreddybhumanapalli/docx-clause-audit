# Evaluation method — how 96.9% is measured

This document is the audit trail for the headline number: what the ground truth is, how it was
authored, how each metric is computed, and exactly where the pipeline is wrong.

> **Scope.** The corpus is synthetic and written for this repository. 96.9% is this repo's number
> on this repo's fixtures. It is not the production figure and is not presented as one.

---

## 1. What is being measured

Three contracts × 75 checksheet items = **225 judgements**. Each judgement has one of four
verdicts:

| Verdict | Meaning |
|---|---|
| `compliant` | the article satisfies the requirement |
| `altered` | the article exists but deviates from the requirement |
| `missing` | no article corresponds to the requirement |
| `contradictory` | two clauses state the same matter differently |

The pipeline's output is a `.docx` with comments. The scorer reads those comments back and
compares them with the ground truth. Nothing in the scoring path reads the pipeline's in-memory
state.

---

## 2. Ground truth

`fixtures/expected-findings.yaml` — 225 verdicts, authored **2026-12-05**, before the review
stage existed.

How it was produced:

1. Each contract was read in full, article by article.
2. For each of the 75 items, the verdict was recorded from the clause text alone.
3. The checksheet's own wording was **not** used to derive the verdict, and neither was any
   pipeline output. The file is therefore an independent instrument: a pipeline that simply
   echoed the checksheet's `requirement` string would score at chance, not at 96.9%.

The header of the file records the method, the author and the date so the provenance is visible
in the repository rather than in a commit message.

### 2.1 The three fixtures

| Fixture | Counterparty | Articles | Planted defects |
|---|---|---|---|
| `tpa-01.docx` | 青葉ヘルスサポート株式会社 | 22 | 5 altered (再委託 2, 支払期日, 漏えい通知, 引継ぎ), 1 contradictory (帳簿保存 5年 vs 3年), 3 missing (責任の上限) |
| `tpa-02.docx` | 港南メディカルオペレーションズ合同会社 | 22 | 4 altered (支払期日, 秘密保持, 帳簿保存, 更新拒絶), 1 contradictory (立入調査 年1回 vs 四半期ごと), 3 missing (反社会的勢力の排除) |
| `tpa-03.docx` | 西日本クレームレビューサービス株式会社 | 22 | 5 altered (再委託, 支払期日, 漏えい通知, 立入調査通知, 引継ぎ), 1 contradictory (賠償上限 6か月 vs 12か月) |

Every defect is a plausible drafting deviation — a two-character period change, a doubled
duration, a missing clause — not a typo. That is deliberate: a demo whose defects are
`支払い` misspelled would prove nothing about clause review.

The model rule set the checksheet derives from is `fixtures/master-agreement.md` (24 clauses,
each with 要求水準 / 監査着眼点 / 適合例).

---

## 3. Metrics

### 3.1 Accuracy

Exact verdict match over all 225 judgements:

```
accuracy = correct / 225
```

A `contradictory` verdict predicted as `altered` counts as wrong, not as "close". That is the
strict reading and the one a reviewer would apply.

### 3.2 Defect precision and recall

Binary collapse — is this item defective at all (`altered` / `missing` / `contradictory`)?

```
precision = flagged defects that are real / all flagged defects
recall    = real defects that were flagged / all real defects
```

Reported because accuracy alone hides the two failure modes that matter in review: flagging
compliant clauses (precision) and staying silent on defective ones (recall).

### 3.3 Anchor accuracy

Did the comment land on a clause the finding is about?

- Compared by **heading**, not article number. Contracts renumber when a clause is missing:
  `引継ぎ` is 第19条 in the checksheet and 第18条 in `tpa-01`, and comparing numbers would score a
  correct anchor as a miss.
- A `contradictory` finding may anchor on the **offending** clause rather than the aligned one;
  the comment text names both, and the scorer accepts either.
- `missing` findings are excluded: by construction they sit on the following heading.

This metric exists to catch regressions in anchor resolution, not to flatter the design — on the
offline path, where alignment is heading-based, it is 100% by construction.

---

## 4. Results

```
accuracy 218/225 = 96.9%
anchor accuracy 24/24 = 100.0%
defect precision 76.7% recall 100.0% (23/23 defects found)

confusion (truth -> actual):
  compliant      -> compliant      195
  compliant      -> altered          7   <-- miss
  altered        -> altered         14
  contradictory  -> contradictory    3
  missing        -> missing          6
```

Per fixture: `tpa-01` 73/75, `tpa-02` 74/75, `tpa-03` 71/75.

**Recall is perfect.** All 14 altered clauses, all 6 missing clauses and all 3 contradictions are
found, with the right verdict. There is no case where the pipeline called a defective clause
compliant.

**Precision is the weak axis.** 7 compliant clauses are flagged `altered`. Every one is the same
failure mode.

---

## 5. The seven misses

| Item | Fixture | Requirement (abridged) | Coverage | Why |
|---|---|---|---|---|
| CS-003 | tpa-02, tpa-03 | 委託者及び受託者の名称が契約に記載されていること | 31% | parties are named in the preamble, which shares almost no bigrams with the item |
| CS-005 | tpa-03 | 法令の引用が定められていること | 28% | the clause paraphrases the statute instead of naming it |
| CS-006 | tpa-03 | 「再委託」が定義されていること | 33% | definition uses 再委託先, item uses 再委託 |
| CS-010 | tpa-01 | 業務範囲の変更手続が定められていること | 33% | clause says 覚書を締結する, item says 変更手続 |
| CS-051 | tpa-01, tpa-03 | 成果物の引渡し方法が定められていること | 33% | 引渡し vs 引き渡す — the stem matches, the okurigana does not |

All five sit at 28–33% coverage, immediately below `coverage_min = 0.34`.

### 5.1 Why the threshold is not simply lowered

Because no threshold separates the two populations. The coverage distribution overlaps:

| | p5 | median | max |
|---|---|---|---|
| compliant | 0.33 | 0.62 | 1.00 |
| altered | 0.09 | 0.50 | 0.86 |

`CS-038` (漏えい通知, genuinely altered: 72時間 → 5営業日) reaches 0.86 coverage because the
surrounding prose is nearly identical — the defect is one number. Lowering the threshold to catch
CS-051 at 0.33 would also accept `CS-047` (altered, 0.30) and `CS-015` (altered, 0.235) as
compliant. The scalar is doing all it can; the remaining gap is lexical, not parametric.

The honest fix is the LLM judge, which reads the clause. That path is implemented
(`LLMJudge`, any OpenAI-compatible endpoint, cached) and is what production runs. It is not in
CI because CI must be deterministic and offline.

### 5.2 Threats to validity

- **The fixtures were written by the same author as the checksheet.** Model clauses, contracts and
  items share drafting vocabulary, which inflates lexical coverage relative to real TPA packages
  from ten different agencies. A real corpus would score lower on this judge.
- **Synthetic defects are cleaner than real ones.** Real deviations are often omissions inside a
  long sentence, or a cross-reference to another contract, neither of which this corpus contains.
- **75 items is small.** One item is 1.3 points; the 7 misses are 3.1 points.
- **Anchor accuracy is 100% by construction offline.** It is a regression guard, not evidence of
  anchoring skill.

---

## 6. Reproducing

```bash
uv sync --extra dev
uv run python scripts/build_fixtures.py     # regenerate the .docx corpus
uv run clause-audit review \
  --contracts fixtures/tpa-01.docx fixtures/tpa-02.docx fixtures/tpa-03.docx \
  --checksheet fixtures/checksheet-75.docx --out out
uv run clause-audit score --out out \
  --expected fixtures/expected-findings.yaml --checksheet fixtures/checksheet-75.docx
```

CI runs the last two commands on every push, so any change that moves the number appears in the
build log.

To regenerate the ground truth (not recommended — it would no longer be independent), the
verdicts live in `fixtures/expected-findings.yaml` with a `meta` block recording author and date.

---

## 7. What would move the number

| Change | Expected effect |
|---|---|
| `LLM judge` on the same fixtures | resolves most of the 7 paraphrase misses; cost and nondeterminism |
| Morphological normalisation (引渡し ≡ 引き渡す) | fixes CS-051, CS-010; risks new false positives |
| Per-category thresholds (定義 / 前文 items are lower-coverage by nature) | fixes CS-003, CS-005, CS-006; needs per-category calibration |
| Real TPA corpus | lower, and more informative |