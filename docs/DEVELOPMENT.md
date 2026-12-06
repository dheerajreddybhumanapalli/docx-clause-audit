# Development

## Setup

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --extra dev
uv run pytest -q
uv run ruff check .
```

`uv sync` installs the package in editable mode, so `uv run clause-audit …` works from anywhere
in the repo.

## The 30-second loop

```bash
make fixtures   # regenerate every .docx from fixtures/source/*.yaml
make demo       # review the three contracts into out/
make score      # print accuracy from those artefacts
make test       # 71 tests
make lint       # ruff check + format --check
```

`out/` is gitignored: the artefacts are outputs, the fixtures are the inputs.

## Conventions

1. **The artefact is the source of truth.** If a change affects what lands in the `.docx`, add or
   update a test that reads the `.docx` back (`tests/test_inject.py`, `tests/test_score.py`), not
   only a test of the function's return value.
2. **No fabricated numbers.** Any accuracy figure in the README or docs must be reproducible by
   the two commands in the Quickstart. If a change moves the number, update
   [`evaluation.md`](evaluation.md) in the same PR.
3. **The offline path stays deterministic.** No network, no clock, no randomness in
   `OfflineJudge`. Anything that calls a model belongs behind `LLMJudge`.
4. **Japanese text is data, not decoration.** Do not NFKC-fold text that is stored or displayed;
   fold only for matching (`docmodel._fold` vs `_clean`).
5. **Small commits**, imperative subjects, one concern per PR.

## Adding a judge

`review.Judge` is a Protocol with one method:

```python
def judge(self, item, article, context="") -> tuple[str, str, str, float]:
    """(verdict, evidence, reason, confidence)"""
```

Implement it, then pass an instance to `review_document(..., judge=...)` or
`pipeline.run_batch(..., backend=...)` after extending `pipeline.make_judge`. Two rules:

- Return `altered` when unsure. Never default to `compliant`: a missed defect is worse than a
  false positive in review.
- `evidence` must be a substring of the article (or of the conflicting article for
  `contradictory`), because injection anchors on it. If it does not match, the comment falls back
  to the article's first run and anchor accuracy drops.

## Adding a checksheet

1. Add the rule to `fixtures/master-agreement.md` (要求水準 / 監査着眼点 / 適合例).
2. Add the item to `fixtures/source/checksheet-75.yaml` with a new `CS-xxx` id.
3. Re-run `make fixtures`, then `make demo && make score`.
4. Author the verdict for each fixture in `fixtures/expected-findings.yaml` **by reading the
   clause**, before looking at what the pipeline says.

The item count in `meta.item_count` and the README's 75 are asserted by
`tests/test_extract.py` and `tests/test_score.py`; update them together.

## Fixtures

`fixtures/*.docx` are generated, never hand-edited:

```bash
uv run python scripts/build_fixtures.py
```

The builder writes one sentence per run (split on `。`) so a comment can anchor to a single
sentence, and uses Yu Mincho 10.5pt so the documents look like the real thing when opened.

## Tests

| File | Covers |
|---|---|
| `test_docmodel.py` | segmentation, headings, run identity |
| `test_extract.py` | both extraction backends, width folding, validation |
| `test_review.py` | alignment, all four verdicts, values, reverse pass |
| `test_inject.py` | comment anchoring, idempotency, body-text invariance |
| `test_score.py` | 218/225, anchor accuracy, defect precision/recall |
| `test_pipeline.py` | docx + JSON outputs, author, backend errors |
| `test_notebook.py` | the Databricks job runs as a script |

Tests are offline and fast (~9s). There is no `live` marker: the LLM path is tested with a fake
client, and CI never needs credentials.