.PHONY: install test lint format clean run

install:
	uv sync --extra dev --extra app --extra azure

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .

# Streamlit needs the app extra; the app itself refuses to start without .env.
run:
	uv run streamlit run app.py

clean:
	rm -rf out .pytest_cache .ruff_cache .cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
