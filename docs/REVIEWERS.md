# Reviewer's guide (5 minutes)

You are a hiring manager or engineer evaluating this repo. Read this first, then
[`ARCHITECTURE.md`](ARCHITECTURE.md) if you want depth.

## What to look at, in order

| # | File | Why it matters |
|---|---|---|
| 1 | `src/clause_audit/review.py` | The whole judgement in one file: alignment, value comparison, coverage, contradiction. `OfflineJudge.judge()` is ~40 lines and readable end to end. |
| 2 | `src/clause_audit/inject.py` | The rarest claim on the resume, in 30 lines: `Document.add_comment(run, …)` anchored to the sentence, with the missing-clause case handled honestly. |
| 3 | `src/clause_audit/score.py` | Accuracy measured from the delivered `.docx`, not from the pipeline's memory. `read_verdicts()` is the whole trick. |
| 4 | `src/clause_audit/values.py` | Why `72時間` and `5営業日` compare, and `四半期ごと` equals `年4回`. |
| 5 | `notebooks/databricks_job.py` | The production shape: one notebook, widgets, five cells, runs locally and on Databricks. |
| 6 | `tests/test_inject.py` | Body text unchanged, anchor inside the evidence paragraph, re-injection is a no-op. |
| 7 | `docs/evaluation.md` | The number, the method, and the seven ways it is wrong. |

## What is genuinely implemented

- A 75-item checksheet extracted from a Word table, with an Azure Document Intelligence adapter
  and an offline fallback that produces identical items.
- Japanese contract segmentation that keeps the `Run` objects comments anchor to.
- Bidirectional review: 75 item verdicts plus a reverse pass over uncovered obligations.
- Four verdicts, with quantified commitments compared across units.
- Real inline Word comments, anchored to the evidence sentence, idempotent on re-run.
- A scorer that reopens the artefact and reports accuracy, defect precision/recall and anchor
  accuracy: **218/225 = 96.9%**, 23/23 defects found.
- 71 offline tests, ruff-clean, CI that reproduces the headline number on every push.
- A Databricks source-format notebook job that CI runs as a plain script.

## What is deliberately NOT claimed

- **No production accuracy.** 96.9% is this repo's number on this repo's synthetic fixtures. The
  resume's 93% is a different corpus and an LLM judge; it is not reproducible here.
- **No live Azure or Databricks run.** Both adapters are implemented and exercised through the
  offline path; no credentials exist in this repo.
- **The offline judge does not read Japanese.** It compares numbers and character bigrams. The
  LLM path is implemented; CI never calls it.
- **No auth, no multi-tenancy, no UI.** See [`ROADMAP.md`](ROADMAP.md).

## How to verify in 60 seconds

```bash
uv sync --extra dev
uv run pytest -q                       # 71 passed
uv run ruff check .                    # All checks passed
uv run clause-audit review \
  --contracts fixtures/tpa-01.docx fixtures/tpa-02.docx fixtures/tpa-03.docx \
  --checksheet fixtures/checksheet-75.docx --out out
uv run clause-audit score --out out \
  --expected fixtures/expected-findings.yaml --checksheet fixtures/checksheet-75.docx
```

Then open `out/tpa-01.reviewed.docx` in Word: 11 comments, each on the clause it concerns.

## Design principles visible in the code

1. **The artefact is the source of truth.** Scoring reads the `.docx`, so a bug that drops a
   comment shows up as a lower number instead of a passing unit test.
2. **Uncommented means compliant.** The scorer makes the same inference a reviewer does; scoring
   only the comments would flatter the pipeline.
3. **Numbers are compared, not words.** One character (`翌月` → `翌々月`) is the whole defect, and
   the value families exist to see it.
4. **Grammar is not content.** Hiragana-only bigrams are dropped, because every clause contains
   them.
5. **A missing clause is a real verdict.** It anchors on the following heading rather than being
   silently skipped.
6. **Honest scope.** The README states what is real and what is a proxy, and the failure modes
   are enumerated with their ids rather than averaged away.