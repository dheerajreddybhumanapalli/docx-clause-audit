# Roadmap

What is real today, and what is deliberately not built.

## Real today

| Capability | Where | State |
|---|---|---|
| 75-item checksheet extraction from a Word table | `extract.py` | offline backend runs in CI; Azure adapter implemented, unexecuted here |
| Japanese article segmentation with run anchors | `docmodel.py` | 22 articles × 3 fixtures, tested |
| Quantified-commitment comparison across units | `values.py` | 5 families, tested |
| Forward review, four verdicts | `review.py` | 96.9% on fixtures |
| Contradiction detection across articles | `review.py` | 3/3 planted contradictions found |
| Reverse review (uncovered obligations) | `review.py` | reported as observations, not scored |
| Inline Word comments anchored to the evidence | `inject.py` | 30 comments across 3 fixtures, idempotent |
| Scoring from the delivered artefact | `score.py` | accuracy, defect precision/recall, anchor accuracy |
| Databricks notebook job | `notebooks/databricks_job.py` | source format, runs as a script in CI |
| 71 offline tests, ruff, CI | `tests/`, `.github/` | green |

## Next (in rough order of value)

1. **LLM judge evaluation.** Run `LLMJudge` over the same 225 judgements and report the delta.
   Expected to resolve most of the 7 paraphrase misses; the interesting output is the
   nondeterminism, which the cache makes visible.
2. **Morphological normalisation.** `引渡し` ≡ `引き渡す` via a small okurigana-insensitive stem
   comparison. Fixes CS-051 and CS-010 without touching the threshold.
3. **Per-category coverage thresholds.** Items in 定義 / 前文 categories are lower-coverage by
   nature; a single global threshold mis-scores them. Needs per-category calibration against the
   ground truth, not a hand-tuned constant.
4. **Real TPA corpus, one agency at a time.** The current fixtures share an author with the
   checksheet, which flatters the judge. The first real contract is the most informative data
   point this project can get.
5. **Table and annex handling.** Real agreements carry 別紙 with fee tables; the checksheet has
   items about them that the current segmenter cannot see.

## Not built, on purpose

- **No UI.** The deliverable is a `.docx`; a web review screen would be a different product.
- **No database or queue.** Three contracts do not need either, and a single-node job is the
  production shape being reproduced.
- **No auth or multi-tenancy.** There is no service to authenticate.
- **No comment-resolution workflow.** Word's threaded replies are a collaboration feature, not a
  review primitive.
- **No claim about production accuracy.** The resume figure comes from a different corpus and an
  LLM judge; this repo reports its own number and says so.