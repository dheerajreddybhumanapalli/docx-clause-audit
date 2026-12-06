.PHONY: install test lint format fixtures demo score clean

install:
	uv sync --extra dev

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .

fixtures:
	uv run python scripts/build_fixtures.py

demo:
	uv run clause-audit review --contracts fixtures/tpa-01.docx fixtures/tpa-02.docx fixtures/tpa-03.docx \
		--checksheet fixtures/checksheet-75.docx --out out

score:
	uv run clause-audit score --out out \
		--expected fixtures/expected-findings.yaml --checksheet fixtures/checksheet-75.docx

clean:
	rm -rf out .pytest_cache .ruff_cache .cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +