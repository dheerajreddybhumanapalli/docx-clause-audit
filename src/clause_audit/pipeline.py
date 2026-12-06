"""One contract in, one reviewed contract plus a findings record out.

This is the function the Databricks notebook calls. Keeping it in the package
rather than in the notebook means the job and the CLI run the same code, and the
pipeline can be tested without a Spark session or a workspace.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .docmodel import parse_document
from .extract import ChecksheetItem, extract_checksheet
from .inject import InjectionReport, inject_comments
from .review import (
    Judge,
    LLMJudge,
    Observation,
    OfflineJudge,
    ReviewConfig,
    Finding,
    compute_boilerplate,
    review_document,
)


@dataclass
class DocumentRun:
    name: str
    title: str
    findings: list[Finding]
    observations: list[Observation]
    report: InjectionReport
    reviewed: Path
    findings_path: Path
    judge: str

    @property
    def defects(self) -> list[Finding]:
        return [f for f in self.findings if f.is_defect]

    @property
    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for finding in self.findings:
            counts[finding.verdict] = counts.get(finding.verdict, 0) + 1
        return counts


def make_judge(backend: str, config: ReviewConfig, client=None) -> Judge:
    if backend == "offline":
        return OfflineJudge(config)
    if backend == "llm":
        if client is None:
            raise ValueError("the llm backend needs a ChatClient")
        return LLMJudge(client)
    raise ValueError(f"unknown judge backend: {backend}")


def run_one(
    contract: str | Path,
    items: list[ChecksheetItem],
    out_dir: str | Path,
    judge: Judge | None = None,
    config: ReviewConfig | None = None,
    author: str | None = None,
) -> DocumentRun:
    contract = Path(contract)
    out_dir = Path(out_dir)
    config = config or ReviewConfig()
    if not config.boilerplate:
        config.boilerplate = compute_boilerplate([item.requirement for item in items])

    document = parse_document(contract)
    result = review_document(document, items, judge=judge, config=config)

    output = out_dir / f"{contract.stem}.reviewed.docx"
    report = inject_comments(
        contract,
        result.findings,
        output,
        **({"author": author} if author else {}),
    )

    findings_path = out_dir / f"{contract.stem}.findings.json"
    findings_path.parent.mkdir(parents=True, exist_ok=True)
    findings_path.write_text(
        json.dumps(
            {
                "document": contract.name,
                "title": document.title,
                "judge": result.judge,
                "counts": {
                    verdict: sum(1 for f in result.findings if f.verdict == verdict)
                    for verdict in ("compliant", "altered", "missing", "contradictory")
                },
                "comments": report.injected,
                "findings": [
                    {
                        "item": f.item_id,
                        "verdict": f.verdict,
                        "severity": f.severity,
                        "article": f.article,
                        "requirement": f.requirement,
                        "reason": f.reason,
                        "evidence": f.evidence,
                        "confidence": f.confidence,
                    }
                    for f in result.findings
                    if f.is_defect
                ],
                "observations": [
                    {
                        "article": o.article,
                        "sentence": o.sentence,
                        "coverage": round(o.coverage, 3),
                    }
                    for o in result.observations
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    return DocumentRun(
        name=contract.stem,
        title=document.title,
        findings=result.findings,
        observations=result.observations,
        report=report,
        reviewed=output,
        findings_path=findings_path,
        judge=result.judge,
    )


def run_batch(
    contracts: Sequence[str | Path],
    checksheet: str | Path,
    out_dir: str | Path,
    backend: str = "offline",
    client=None,
) -> list[DocumentRun]:
    """Review every contract in ``contracts`` against one checksheet."""
    items = extract_checksheet(checksheet).items
    config = ReviewConfig()
    config.boilerplate = compute_boilerplate([item.requirement for item in items])
    judge = make_judge(backend, config, client)
    return [
        run_one(contract, items, out_dir, judge=judge, config=config)
        for contract in contracts
    ]
