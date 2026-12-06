"""The Databricks job must run outside Databricks too, or CI cannot cover it."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NOTEBOOK = ROOT / "notebooks" / "databricks_job.py"


@pytest.fixture(scope="module")
def run(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("notebook")
    result = subprocess.run(
        [sys.executable, str(NOTEBOOK), "--out", str(out)],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    return out


def test_notebook_is_databricks_source_format() -> None:
    first = NOTEBOOK.read_text(encoding="utf-8").splitlines()[0]
    assert first.startswith("# Databricks notebook source")


def test_notebook_runs_as_a_plain_script(run) -> None:
    assert (run / "tpa-01.reviewed.docx").exists()
    assert (run / "tpa-01.findings.json").exists()


def test_notebook_produces_the_scoring_output(run) -> None:
    reports = sorted(p.name for p in run.glob("*.reviewed.docx"))
    assert reports == [
        "tpa-01.reviewed.docx",
        "tpa-02.reviewed.docx",
        "tpa-03.reviewed.docx",
    ]


def test_notebook_is_declared_as_a_dependency_free_entrypoint() -> None:
    text = NOTEBOOK.read_text(encoding="utf-8")
    assert "%pip install --quiet python-docx==1.2.0 pyyaml" in text
    assert "dbutils.widgets.get" in text
