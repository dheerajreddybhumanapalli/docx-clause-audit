# Contributing

Thanks for reading this far. The bar for a change here is the same as the bar for the code:
it must be reproducible, offline by default, and honest about what it proves.

## Ground rules

1. **No fabricated numbers.** Do not add accuracy, latency or coverage claims that are not
   backed by a runnable command in this repository. If your change moves the headline number,
   update [`docs/evaluation.md`](docs/evaluation.md) in the same PR and say why.
2. **Fixtures stay synthetic.** Every document under `fixtures/` is fictional. Do not add real
   client contracts, counterparties or claim data.
3. **Offline by default.** `pytest`, the CLI and CI must run with no credentials and no network.
   Model calls live behind `LLMJudge` and are never exercised in CI.
4. **The artefact is the source of truth.** Behaviour that affects the delivered `.docx` needs a
   test that reopens the `.docx`.
5. **Ruff-clean.** `uv run ruff check .` and `uv run ruff format --check .` must pass.

## Setup

```bash
uv sync --extra dev
uv run pytest -q
```

## Making a change

1. Open an issue first for anything that changes the pipeline's behaviour or the fixtures — the
   issue is where the design argument belongs.
2. Branch from `main`: `feat/<area>-<slug>`, `fix/<area>-<slug>` or `docs/<slug>`.
3. Keep commits focused; imperative subject lines (`inject: anchor missing clauses on the next
   heading`).
4. Run `make test lint demo score` before pushing.
5. Open a PR using the template. In the body, state how you verified the change and whether the
   headline number moved.

## Reporting a problem

Use the bug report template. The most useful detail is the input: which fixture, which
`CS-xxx` id, and the comment text you got versus what you expected.

## Adding a check or a fixture

See [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md#adding-a-checksheet) — the short version is:
model rule first, then the checksheet item, then regenerate fixtures, then author the ground
truth by reading the clause before looking at the pipeline's answer.

## Code of conduct

By participating you agree to abide by the [Code of Conduct](CODE_OF_CONDUCT.md).