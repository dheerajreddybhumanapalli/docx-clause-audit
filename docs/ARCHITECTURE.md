# Architecture

How a contract becomes a set of anchored comments, and why each stage is shaped the way it is.

---

## 1. The shape of the problem

A healthcare-outsourcing agreement (医療事務受託基本契約書) is a 20–25 article Japanese contract.
The audit question is not "is this contract good?" but "does article *N* satisfy check *M*?",
repeated 75 times per contract. Three things make that harder than a text-similarity task:

1. **The checksheet is not written like the contract.** Items read as audit criteria
   (`委託料の支払期日が翌月末日であることが定められていること`); clauses read as drafting
   (`委託料は、当月分を翌月末日までに支払う。`). Vocabulary overlap is real but partial.
2. **The numbers are the finding.** `翌月末日` vs `翌々月末日` is the whole defect, and it is one
   character apart. A bag-of-words score cannot see it.
3. **The deliverable is a marked-up document.** A list of findings in JSON is not what a
   reviewer signs off on; the comment has to sit on the clause.

So the pipeline is: extract → segment → align → judge → inject → score, with the judge behind
a protocol so the deterministic path (CI, no credentials) and the LLM path (production) are the
same program.

---

## 2. Stages

### 2.1 `extract.py` — checksheet in, `ChecksheetItem[]` out

Two backends behind one function, `extract_checksheet(path, backend=...)`:

| Backend | Source | When |
|---|---|---|
| `azure` | Document Intelligence `prebuilt-layout`, table rows → cells | production; needs `DOCINTEL_ENDPOINT` / `DOCINTEL_KEY` |
| `offline` | python-docx table walk | default; no credentials, deterministic |

Both produce the same `ChecksheetItem`:

```python
ChecksheetItem(
    id="CS-019",
    article="第6条（委託料及び支払方法）",
    article_number=6,
    heading="支払期日",
    category="支払",
    severity="高",
    requirement="委託料の支払期日が翌月末日であることが定められていること",
    evidence_hint="支払条項に支払期日があるか",
    source_confidence=1.0,
)
```

Two details that only appear in production data:

- **Width folding is not display folding.** `第５条` (full-width) and `第5条` must parse the same,
  but the stored heading keeps its original characters because a reviewer reads it. `_clean()`
  normalises whitespace only; `_fold()` applies NFKC and is used for matching alone.
- **Header aliases.** Real checksheets say 項番 / No. / ID, 条項, 重要度 / リスク. The reader maps
  aliases rather than requiring one spelling.

Rows that fail validation (no id, unknown severity, empty requirement) raise `ExtractionError`
with the row number — a silently dropped check is worse than a failed run.

### 2.2 `docmodel.py` — segmentation with run identity

`parse_document(path)` → `DocumentModel(title, preamble, articles[])`. An article is
`Article(number, heading, paragraphs[])`, and every paragraph is a `ParagraphRef` holding the
live `Paragraph` **and its `Run` objects**.

That last part is the load-bearing detail. `Document.add_comment()` needs a `Run`, not a string,
and a `Run` obtained from a different `Document` instance is detached: the comment is created in
memory and vanishes on save. Hence:

```python
document = Document(str(source))  # one instance
model = build_model(document, source)  # parsed from that instance
...  # comments added to its runs
document.save(output)
```

`parse_document()` is a convenience wrapper that opens the file and calls `build_model()`.

Headings are `第N条（見出し）`, with `附則` / `別紙` recognised as unnumbered articles. The
fixture builder writes **one sentence per run**, which is what makes a sentence-level anchor
possible; real documents with mid-sentence run splits simply yield shorter anchors, and
`ParagraphRef.run_containing()` falls back to the first non-empty run so a finding always lands
somewhere inside its clause.

### 2.3 `values.py` — quantified commitments

`extract_values(text)` returns `Value(raw, family, amount, unit)` for five families:

| Family | Examples | Normalisation |
|---|---|---|
| `duration` | 30日, 5営業日, 72時間, 2週間 | hours (5営業日 ≡ 72時間 by the 8h/day convention used in the fixtures) |
| `years` / `months` | 3年間, 6か月 | months |
| `percent` | 10%, 20パーセント | percent |
| `frequency` | 年1回, 四半期ごと, 毎月 | times per year (四半期ごと ≡ 年4回) |
| `payment` | 翌月末日, 翌々月末日, 月末 | ordinal token |

Comparing within a family is what turns "the numbers differ" into a finding. `72時間` vs `5営業日`
is *not* a conflict; `翌月末日` vs `翌々月末日` is.

### 2.4 `review.py` — alignment, then judgement

**Alignment** (`align`) scores every article for an item using heading match plus content-bigram
coverage, and returns the best article above `align_min` (0.34). All 75 items align to the right
article on all three fixtures; the three items whose clause is absent return `None` and become
`missing`.

**Bigrams carry content only.** `bigrams()` keeps bigrams containing a kanji or katakana and
drops pure-hiragana ones (`こと`, `られ`, `てい`). Those are grammar: every clause and every
requirement contains them, so counting them makes an empty clause look half-compliant. This is
also why the boilerplate set (bigrams in ≥40% of requirements) is small and mostly `定め` / `が定`.

**Judgement** is the `Judge` protocol:

```python
class Judge(Protocol):
    def judge(self, item, article, context="") -> tuple[str, str, str, float]:
        """(verdict, evidence, reason, confidence)"""
```

`OfflineJudge` (default) applies, in order:

1. **Value conflict** — for each family the requirement quantifies, if the article quantifies the
   same family differently → `altered`, quoting both values.
2. **Value satisfaction** — if every required family is present and matches → `compliant`, even
   when the prose differs. This is what catches `支払期日` written in a different sentence shape.
3. **Coverage** — content-bigram coverage of requirement against article + preamble; below
   `coverage_min` → `altered` with the coverage percentage in the reason.

`LLMJudge` sends the item, the article and the contract preamble to any OpenAI-compatible
`/chat/completions` endpoint with a JSON schema (`verdict`, `evidence`, `reason`, `confidence`),
and coerces an unknown verdict to `altered` — never silently to `compliant`. Responses are cached
by `CachedClient` on a SHA-256 of (system, user, schema), so re-runs are free and reproducible.

**Contradiction** (`detect_contradiction`) runs only when the aligned article satisfies the item.
It looks for another article whose sentence shares a **kanji term of ≥4 characters** with the
requirement (`賠償責任`, `立入調査`, `帳簿記録`) and quantifies the same family differently.
The term rule is what stops `漏えい通知(72時間)` from colliding with `引継ぎ(90日)`, and the
temporal-suffix filter (`契約終了後`, `5営業日`) is what stops every deadline from contradicting
every other one.

**Reverse review** (`review_reverse`) walks every sentence that carries an obligation marker
(`ものとする`, `しなければならない`, `ことができる`, …), skips definitions, and reports the ones no
checksheet item covers above `reverse_min`. These are `Observation`s, deliberately **not**
findings: an uncovered obligation is a question for the reviewer, not a defect, and it is not
scored.

### 2.5 `inject.py` — one comment per defect

`inject_comments(source, findings, output)` copies the contract and annotates it.

- **Anchor resolution:** the quoted evidence sentence → the run containing it (with 24- and
  12-character fallbacks); otherwise the first run of the aligned article.
- **Missing clauses** have no text. Their comment goes on the heading of the article that follows
  the gap — where a reviewer would write it by hand.
- **Comment text** is `CS-019｜改変｜重要度 高｜支払期日` + 要求水準 + 所見 + 根拠. The leading id is
  what makes the artefact self-describing, and what lets the scorer read verdicts back out.
- **Compliant items are not commented.** A review that annotates the 90% that is fine buries the
  10% that is not.
- **Re-injection is a no-op:** ids already present in `document.comments` are skipped and
  reported, so a re-run cannot double-annotate.

### 2.6 `score.py` — measure the artefact

`read_verdicts(path)` parses `CS-…` and the verdict label out of each comment. An item with no
comment reads as `compliant`, which is the inference a reviewer makes. `score_document()` then
reports:

| Metric | Definition |
|---|---|
| **accuracy** | exact verdict match over all 75 items |
| **defect precision / recall** | binary: did the pipeline flag an item that is genuinely defective |
| **anchor accuracy** | did the comment land on the clause the finding is about — compared by **heading**, not article number, because contracts renumber when a clause is missing; contradictions may anchor on the offending clause, which the comment text names |

`aggregate()`, `render()` and `to_json()` exist so the notebook, the CLI and CI print the same
numbers.

### 2.7 `pipeline.py` and the job

`run_one()` / `run_batch()` are the only entry points the job uses: contract in, annotated
`.docx` + findings JSON out. `notebooks/databricks_job.py` is Databricks source format — widgets
for `input_dir`, `checksheet_path`, `output_dir`, `llm_backend` — and because `%MAGIC` lines are
comments, CI executes the identical file as a script.

---

## 3. Data flow

```
extract_checksheet ──► ChecksheetItem[75]
                              │
parse_document ──► DocumentModel ──► align(item) ──► Article
                              │              │
                              │              └─► Judge.judge(item, article, preamble)
                              │                     └─► (verdict, evidence, reason, confidence)
                              │                              │
                              └─► detect_contradiction ──────┤
                                                             ▼
                                                          Finding[]
                                                             │
                              inject_comments ───────────────┤
                                                             ▼
                                              out/tpa-0N.reviewed.docx
                                                             │
                              score ─────────────────────────┤
                                                             ▼
                                        accuracy / precision / recall
```

---

## 4. What is deliberately simple

- **Single node.** Three contracts of 22 articles each; Spark is not used for the review, only for
  `display()` when a session exists.
- **No database.** Findings are a JSON file next to the `.docx`.
- **No queue, no retries.** `run_batch` is a loop; a failure raises and stops the job.
- **One checksheet format.** A five-column Word table. Real checksheets with merged cells or
  multi-row items would need a different reader, not a different pipeline.