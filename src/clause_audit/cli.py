"""``clause-audit`` — review contracts, then score the artefact you produced."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .extract import extract_checksheet
from .llm import CachedClient, OpenAICompatibleClient
from .pipeline import run_batch
from .score import (
    aggregate,
    load_expected,
    load_headings,
    render,
    score_directory,
    to_json,
)


def _review(args: argparse.Namespace) -> int:
    client = None
    if args.judge == "llm":
        client = CachedClient(
            OpenAICompatibleClient(model=os.environ.get("LLM_MODEL", "gpt-4o-mini")),
            Path(args.cache_dir),
        )
    runs = run_batch(args.contracts, args.checksheet, args.out, backend=args.judge, client=client)
    for run in runs:
        counts = ", ".join(f"{k} {v}" for k, v in sorted(run.counts.items()))
        print(f"{run.name}: {run.report.injected} comments ({counts})")
        print(f"  -> {run.reviewed}")
        print(f"  -> {run.findings_path}")
    print(f"\n{len(runs)} contract(s) reviewed with the {args.judge} judge")
    return 0


def _score(args: argparse.Namespace) -> int:
    expected = load_expected(args.expected)
    headings = load_headings(args.checksheet) if args.checksheet else None
    reports = score_directory(args.out, expected, headings)
    if not reports:
        print(f"no reviewed documents in {args.out}; run `clause-audit review` first")
        return 2
    if args.json:
        print(to_json(reports))
    print(render(aggregate(reports)))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clause-audit",
        description="Audit Japanese TPA contracts against a checksheet and write the findings as Word comments.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    review = sub.add_parser("review", help="review contracts and write annotated .docx files")
    review.add_argument("--contracts", nargs="+", required=True, help="contract .docx files")
    review.add_argument("--checksheet", required=True, help="checksheet .docx")
    review.add_argument("--out", default="out", help="output directory (default: out)")
    review.add_argument(
        "--judge",
        choices=("offline", "llm"),
        default="offline",
        help="offline is deterministic and needs no credentials",
    )
    review.add_argument("--cache-dir", default=".cache/llm", help="LLM response cache")
    review.set_defaults(func=_review)

    score = sub.add_parser("score", help="score reviewed .docx files against ground truth")
    score.add_argument("--out", default="out", help="directory of reviewed .docx files")
    score.add_argument("--expected", required=True, help="expected-findings.yaml")
    score.add_argument("--checksheet", help="checksheet .docx, enables anchor accuracy")
    score.add_argument("--json", action="store_true", help="also emit machine-readable JSON")
    score.set_defaults(func=_score)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
