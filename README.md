<div align="center">

# Clause Audit

**Clause-level audit of Japanese healthcare-outsourcing agreements — a 75-item checksheet, bidirectional review, and findings written back into the `.docx` as inline Word comments.**

[![Python](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/)
[![python-docx](https://img.shields.io/badge/python--docx-1.2.0-2B579A.svg)](https://python-docx.readthedocs.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![CI](https://github.com/dheerajreddybhumanapalli/docx-clause-audit/actions/workflows/ci.yml/badge.svg)](https://github.com/dheerajreddybhumanapalli/docx-clause-audit/actions/workflows/ci.yml)
[![Azure Document Intelligence](https://img.shields.io/badge/Azure-Document%20Intelligence-0078D4.svg)](docs/ARCHITECTURE.md)
[![Databricks job](https://img.shields.io/badge/Databricks-notebook%20job-FF3621.svg)](notebooks/databricks_job.py)

</div>

---

## What this is

A working implementation of the review a healthcare-outsourcing contract actually gets:
someone reads the agreement against a checksheet of 75 things that must be true, and writes
their findings in the margin next to the clause that offends.

The pipeline does that automatically, in Japanese, end to end:

1. **Extract the checksheet** from a Word document with Azure AI Document Intelligence
   (`prebuilt-layout`) — 75 rows, five columns, each with an article number, a severity and a
   requirement written as an audit criterion.
2. **Segment each TPA contract** into articles (`第5条（再委託）`), keeping the `Run` objects
   that Word comments anchor to.
3. **Review in both directions.** Checksheet → contract: does this article satisfy this item,
   is it altered, is it missing, does another clause contradict it. Contract → checksheet:
   which obligations does no item cover.
4. **Write the findings back** as inline comments on the sentence they rest on, via
   `Document.add_comment(runs, ...)` — no XML hacking.
5. **Score the delivered document**, not the pipeline's memory: reopen the `.docx`, read the
   verdicts back out of the comment text, compare with independently authored ground truth.

The corpus is **fictional** — written for this repository. No client contract, no real
counterparty, insurer or agency appears anywhere in it.

---

## The number, measured not asserted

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

Every planted defect is found — 14 altered clauses, 6 missing clauses, 3 internal
contradictions. The 7 misses are all one failure mode, described in
[`docs/evaluation.md`](docs/evaluation.md): an item written as an audit criterion
(…が定められていること) against a clause written in drafting style scores 31–33% lexical
coverage, just under the threshold.

> This is a clean-room demo, so its number is its own. It is **not** a reproduction of the
> production figure on the resume — see [Honest scope note](#honest-scope-note).

---

## Quickstart

Requires **Python 3.12** and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/dheerajreddybhumanapalli/docx-clause-audit.git
cd docx-clause-audit

uv sync --extra dev

# review all three fictional TPA contracts
uv run clause-audit review \
  --contracts fixtures/tpa-01.docx fixtures/tpa-02.docx fixtures/tpa-03.docx \
  --checksheet fixtures/checksheet-75.docx --out out

# score what was actually written into those files
uv run clause-audit score --out out \
  --expected fixtures/expected-findings.yaml --checksheet fixtures/checksheet-75.docx
```

Output:

```
tpa-01: 11 comments (altered 7, compliant 64, contradictory 1, missing 3)
  -> out/tpa-01.reviewed.docx
  -> out/tpa-01.findings.json
tpa-02: 9 comments (altered 5, compliant 66, contradictory 1, missing 3)
tpa-03: 10 comments (altered 9, compliant 65, contradictory 1)

3 contract(s) reviewed with the offline judge
```

Open `out/tpa-01.reviewed.docx` in Word. Each comment sits on the clause it is about and
starts with its checksheet id:

```
CS-019｜改変｜重要度 高｜支払期日
要求水準: 委託料の支払期日が翌月末日であること
所見: 要求は「翌月末日」だが、第6条（委託料及び支払方法）は「翌々月末日」としている（支払期日）。
根拠: 委託料は、当月分を翌々月末日までに支払う。
```

No credentials, no network, no model download: the default judge is deterministic and
offline. `make demo` and `make score` do the same two commands.

---

## Pipeline

| Stage | Module | What it decides |
|---|---|---|
| Checksheet extraction | `extract.py` | 75 items with id, article, heading, severity, requirement |
| Segmentation | `docmodel.py` | article boundaries + the run each sentence lives in |
| Value extraction | `values.py` | durations, percentages, frequencies, payment terms — normalised (72時間 ≡ 5営業日) |
| Alignment | `review.py` | which article an item is about |
| Forward review | `review.py` | compliant / altered / missing / contradictory |
| Reverse review | `review.py` | obligations no item covers |
| Injection | `inject.py` | one comment per defect, anchored to the evidence run |
| Scoring | `score.py` | accuracy, defect precision/recall, anchor accuracy |
| Job | `notebooks/databricks_job.py` | the production-shaped entry point |

Two design decisions carry most of the weight:

**Comments anchor to runs, not to text.** `python-docx` puts `w:commentRangeStart` /
`w:commentRangeEnd` around the run you pass, so the note lands on the exact sentence. A run
from a *second* `Document` object is detached from the file being saved, which is why
`docmodel.build_model()` exists and injection parses and comments one instance.

**Uncommented means compliant.** Scoring only the comments would flatter the pipeline by
ignoring everything it stayed silent about, so the scorer makes the same inference a reviewer
does: no comment, no finding.

---

## Architecture

```
   fixtures/checksheet-75.docx                 fixtures/tpa-0N.docx
   (Word table, 75 rows)                       (22 articles, 1 sentence per run)
            │                                          │
   ┌────────▼─────────┐                        ┌───────▼────────┐
   │ extract.py       │                        │ docmodel.py    │
   │ Document Intel.  │                        │ 第N条（見出し） │
   │ or offline table │                        │ + Run anchors  │
   └────────┬─────────┘                        └───────┬────────┘
            │  ChecksheetItem[]                          │ DocumentModel
            └───────────────────┬──────────────────────┘
                                ▼
                    ┌───────────────────────┐
                    │ review.py             │
                    │  align → judge        │  Judge protocol:
                    │  detect_contradiction │   OfflineJudge (default, deterministic)
                    │  review_reverse       │   LLMJudge (OpenAI-compatible, cached)
                    └───────────┬───────────┘
                                ▼  Finding[]
                    ┌───────────────────────┐
                    │ inject.py             │  Document.add_comment(run, …)
                    │ out/tpa-0N.reviewed.docx
                    └───────────┬───────────┘
                                ▼
                    ┌───────────────────────┐
                    │ score.py              │  reads verdicts back out of the .docx
                    │ vs expected-findings  │  accuracy / precision / recall
                    └───────────────────────┘
```

Full detail in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Project layout

```
docx-clause-audit/
├── src/clause_audit/
│   ├── extract.py      Document Intelligence adapter + offline table reader
│   ├── docmodel.py     article segmentation, run-level anchors
│   ├── values.py       quantified commitments, normalised across units
│   ├── review.py       alignment, forward + reverse review, both judges
│   ├── inject.py       inline Word comments anchored to the evidence
│   ├── score.py        accuracy from the artefact
│   ├── pipeline.py     run_one / run_batch — the one call the job makes
│   ├── llm.py          OpenAI-compatible client + on-disk cache
│   └── cli.py          `clause-audit review` / `clause-audit score`
├── notebooks/
│   └── databricks_job.py   Databricks source-format notebook job
├── fixtures/
│   ├── master-agreement.md     24 model clauses the checksheet derives from
│   ├── checksheet-75.docx      the 75-item checksheet (pipeline input)
│   ├── tpa-01..03.docx         22-article fictional contracts
│   ├── expected-findings.yaml  225 independently authored verdicts
│   └── source/                 YAML the .docx files are generated from
├── scripts/build_fixtures.py    regenerates every fixture
├── tests/                       71 tests, fully offline
├── docs/                        architecture, evaluation method, reviewer guide
└── .github/workflows/ci.yml     lint + test + reproduce the headline number
```

---

## Testing

```bash
uv run pytest          # 71 passed, no network
uv run ruff check .    # All checks passed
```

| Layer | Test file | What it proves |
|---|---|---|
| Segmentation | `test_docmodel.py` | headings, appendices, run identity, sentence splitting |
| Extraction | `test_extract.py` | 75 rows match the authored YAML, full-width vs half-width headings |
| Values | `test_review.py` | 72時間 ≠ 5営業日, 四半期ごと ≡ 年4回 |
| Review | `test_review.py` | alignment for all 75 items, altered/missing/contradictory detection, reverse pass ignores definitions |
| Injection | `test_inject.py` | comment count, body text unchanged, anchor inside the evidence paragraph, idempotent re-run |
| Scoring | `test_score.py` | 218/225, 24/24 anchors, defect recall 1.0, uncommented = compliant |
| Pipeline | `test_pipeline.py` | docx + findings JSON per contract, custom author, backend validation |
| Job | `test_notebook.py` | the Databricks notebook runs as a plain script in CI |

CI additionally runs the two CLI commands and prints the accuracy, so a change that moves the
number shows up in the build log.

---

## Configuration

Everything is optional; the defaults are fully offline. See [`.env.example`](.env.example).

```bash
CLAUSE_AUDIT_LLM_BACKEND=llm     # notebook job: use the LLM judge
LLM_BASE_URL=...                 # any OpenAI-compatible /chat/completions endpoint
LLM_MODEL=...
LLM_API_KEY=...

DOCINTEL_ENDPOINT=...            # Azure AI Document Intelligence
DOCINTEL_KEY=...
```

---

## Documentation

| Document | Contents |
|---|---|
| [`docs/REVIEWERS.md`](docs/REVIEWERS.md) | **Start here** — 5-minute evaluation guide |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | stages, data model, anchoring mechanics, judge protocol |
| [`docs/evaluation.md`](docs/evaluation.md) | how 96.9% is measured, and the 7 ways it is wrong |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | setup, conventions, adding a judge or a check |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | what is real today vs. next |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | ground rules |

---

## Honest scope note

This repository is a **clean-room demo of a production system**, not the production system.

- **The corpus is synthetic.** Every contract, the checksheet and the ground truth were written
  for this repo. They are realistic in shape — 22 articles, 75 checks, quantified obligations —
  but no client document, counterparty or claim is represented.
- **96.9% is this repo's number, on this repo's fixtures.** The resume's 93% comes from a
  different corpus, a different checksheet and an LLM judge; it is not reproducible from here
  and is not claimed to be.
- **The fixtures flatter the offline judge.** The same author wrote the model clauses and the
  contracts, so drafting vocabulary overlaps more than it would with real TPA packages. The
  failure mode that produces is documented rather than hidden: 7 false positives, all
  paraphrase, all listed in [`docs/evaluation.md`](docs/evaluation.md).
- **The offline judge is a deterministic proxy.** It compares quantified commitments and
  character bigrams; it does not read Japanese. `LLMJudge` is the production path and is
  implemented against any OpenAI-compatible endpoint, but CI never calls it.
- **Azure Document Intelligence is implemented, not executed here.** No credentials in this
  repo; the `offline` backend reads the same table with python-docx and produces identical
  items.
- **The Databricks job is source-format and runs locally.** It was not executed on a
  workspace; `tests/test_notebook.py` runs the identical file as a script.

See [`docs/ROADMAP.md`](docs/ROADMAP.md) for what is deliberately not built.

---

## License

MIT — see [LICENSE](LICENSE).