from __future__ import annotations

import json
from pathlib import Path

import pytest
from docx import Document

from clause_audit.extract import extract_checksheet
from clause_audit.pipeline import make_judge, run_batch, run_one
from clause_audit.review import OfflineJudge, ReviewConfig
from clause_audit.score import load_expected, score_directory

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
CONTRACTS = [FIXTURES / f"tpa-0{n}.docx" for n in (1, 2, 3)]


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    out = tmp_path_factory.mktemp("batch")
    return run_batch(CONTRACTS, FIXTURES / "checksheet-75.docx", out), out


def test_batch_reviews_every_contract(runs) -> None:
    results, _ = runs
    assert [r.name for r in results] == ["tpa-01", "tpa-02", "tpa-03"]
    assert sum(r.report.injected for r in results) == 30


def test_each_run_writes_a_docx_and_a_findings_record(runs) -> None:
    results, _ = runs
    for run in results:
        assert run.reviewed.exists()
        assert run.findings_path.exists()
        payload = json.loads(run.findings_path.read_text(encoding="utf-8"))
        assert payload["document"] == f"{run.name}.docx"
        assert payload["judge"] == "offline"
        assert len(payload["findings"]) == len(run.defects)


def test_findings_record_is_consistent_with_the_comments(runs) -> None:
    results, _ = runs
    for run in results:
        payload = json.loads(run.findings_path.read_text(encoding="utf-8"))
        assert payload["comments"] == len(payload["findings"]) == run.report.injected
        assert sum(payload["counts"].values()) == 75


def test_counts_cover_every_item(runs) -> None:
    results, _ = runs
    assert results[0].counts == {
        "compliant": 64,
        "altered": 7,
        "missing": 3,
        "contradictory": 1,
    }


def test_pipeline_output_scores_against_ground_truth(runs) -> None:
    _, out = runs
    reports = score_directory(out, load_expected(FIXTURES / "expected-findings.yaml"))
    assert sum(r.correct for r in reports) == 218


def test_reverse_pass_records_observations(runs) -> None:
    results, _ = runs
    assert sum(len(r.observations) for r in results) >= 1


def test_llm_backend_needs_a_client() -> None:
    with pytest.raises(ValueError, match="ChatClient"):
        make_judge("llm", ReviewConfig())


def test_unknown_backend_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown judge"):
        make_judge("magic", ReviewConfig())


def test_run_one_accepts_a_custom_author(tmp_path) -> None:
    run = run_one(CONTRACTS[0], _items(), tmp_path, author="Dheeraj")
    assert {c.author for c in Document(str(run.reviewed)).comments} == {"Dheeraj"}


def _items():
    return extract_checksheet(FIXTURES / "checksheet-75.docx").items


def test_offline_judge_is_the_default() -> None:
    assert isinstance(make_judge("offline", ReviewConfig()), OfflineJudge)
