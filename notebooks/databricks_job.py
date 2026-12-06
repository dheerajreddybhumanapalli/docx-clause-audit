# Databricks notebook source
# MAGIC %md
# MAGIC # 契約条項レビュー・ジョブ（Clause Audit）
# MAGIC
# MAGIC 医療事務受託（TPA）契約の `.docx` を、監査チェックシート 75 項目と突き合わせ、
# MAGIC 指摘を **Word のインラインコメント**として本文に差し込むジョブです。
# MAGIC
# MAGIC このノートブックは本番システムの *クリーンルーム再実装* です。取り扱う契約書・
# MAGIC チェックシート・正解データはすべて架空（`fixtures/`）で、実在の取引先・保険者・
# MAGIC 代理店の文書は一切含みません。
# MAGIC
# MAGIC | ステップ | 実装 |
# MAGIC |---|---|
# MAGIC | チェックシート抽出 | Azure Document Intelligence（`prebuilt-layout`）。資格情報が無ければ `offline` バックエンドが python-docx で同じ表を読む |
# MAGIC | 契約の条項分割 | `第N条（見出し）` を検出し、コメントのアンカーになる Run を保持 |
# MAGIC | 双方向レビュー | チェックシート→契約（判定）と 契約→チェックシート（未カバー義務） |
# MAGIC | 指摘の反映 | `Document.add_comment(runs, ...)` で該当文にアンカー |
# MAGIC | 精度測定 | 生成した `.docx` からコメントを読み戻し、正解データと照合 |

# COMMAND ----------

# MAGIC %md
# MAGIC ## 1. 依存関係
# MAGIC
# MAGIC 本番クラスタではこのセルで入れます。ローカル実行時は `# MAGIC` 行がコメントなので無視されます。

# COMMAND ----------

# MAGIC %pip install --quiet python-docx==1.2.0 pyyaml

# COMMAND ----------

# MAGIC %md
# MAGIC ## 2. パラメータ
# MAGIC
# MAGIC Databricks ではウィジェット、ローカルではコマンドライン引数（`python notebooks/databricks_job.py --out out`）。

# COMMAND ----------

import argparse
import os
import sys
from pathlib import Path

NOTEBOOK = (
    Path(__file__).resolve()
    if "__file__" in globals()
    else Path.cwd() / "notebooks" / "databricks_job.py"
)
ROOT = NOTEBOOK.parent.parent
if (ROOT / "src").exists() and str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from clause_audit.pipeline import run_batch
from clause_audit.score import (
    aggregate,
    load_expected,
    load_headings,
    render,
    score_directory,
)

DEFAULTS = {
    "input_dir": str(ROOT / "fixtures"),
    "checksheet_path": str(ROOT / "fixtures" / "checksheet-75.docx"),
    "output_dir": str(ROOT / "out"),
    "llm_backend": "offline",
    "expected_path": str(ROOT / "fixtures" / "expected-findings.yaml"),
}


def widget(name: str, default: str) -> str:
    """Databricks widget if present, otherwise the default or the environment.

    ``dbutils`` only exists inside a notebook session; everywhere else the
    environment variable wins so the job is testable from CI.
    """
    try:
        return dbutils.widgets.get(name)  # type: ignore[name-defined]  # noqa: F821
    except Exception:  # noqa: BLE001 - dbutils raises a platform-specific error
        return os.environ.get(f"CLAUSE_AUDIT_{name.upper()}", default)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Review TPA contracts against a checksheet.")
    parser.add_argument("--input-dir", default=widget("input_dir", DEFAULTS["input_dir"]))
    parser.add_argument(
        "--checksheet", default=widget("checksheet_path", DEFAULTS["checksheet_path"])
    )
    parser.add_argument("--out", default=widget("output_dir", DEFAULTS["output_dir"]))
    parser.add_argument("--judge", default=widget("llm_backend", DEFAULTS["llm_backend"]))
    parser.add_argument("--expected", default=widget("expected_path", DEFAULTS["expected_path"]))
    return parser.parse_args()


args = parse_args()
print(f"input      : {args.input_dir}")
print(f"checksheet : {args.checksheet}")
print(f"output     : {args.out}")
print(f"judge      : {args.judge}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 3. レビュー実行
# MAGIC
# MAGIC `run_batch()` が 1 契約ごとに「条項分割 → 双方向レビュー → コメント挿入 → 指摘 JSON 出力」を行います。
# MAGIC 契約は数件・数十ページなのでシングルノードで十分で、Spark は使いません（本番も同じ構成）。

# COMMAND ----------

contracts = [
    str(path)
    for path in sorted(Path(args.input_dir).glob("tpa-*.docx"))
    if not path.stem.endswith(".reviewed")
]
if not contracts:
    raise FileNotFoundError(f"契約 .docx が見つかりません: {args.input_dir}")

runs = run_batch(contracts, args.checksheet, args.out, backend=args.judge)

for run in runs:
    counts = ", ".join(f"{verdict} {count}" for verdict, count in sorted(run.counts.items()))
    print(f"{run.name:8s} {run.report.injected:3d} comments  ({counts})")
    print(f"         -> {run.reviewed}")
    print(f"         -> {run.findings_path}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 4. 精度測定
# MAGIC
# MAGIC 出力した `.docx` を読み戻し、コメントの判定を正解データと照合します。
# MAGIC パイプラインの内部状態ではなく **成果物** を測るのが要点です。

# COMMAND ----------

if Path(args.expected).exists():
    expected = load_expected(args.expected)
    headings = load_headings(args.checksheet)
    reports = score_directory(args.out, expected, headings)
    print(render(aggregate(reports)))
else:
    print(f"正解データが無いため採点をスキップします: {args.expected}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 5. 結果の確認
# MAGIC
# MAGIC `out/<契約名>.reviewed.docx` を Word で開くと、指摘が該当条文の横にコメントとして表示されます。
# MAGIC コメント本文の先頭はチェックシート ID（`CS-019` など）なので、指摘 JSON と 1 対 1 で追跡できます。

# COMMAND ----------

# Databricks injects these; they do not exist when the notebook runs as a script.
spark = globals().get("spark")
display = globals().get("display")

if spark is not None and display is not None:
    rows = [
        {
            "document": run.name,
            "title": run.title,
            "comments": run.report.injected,
            "altered": run.counts.get("altered", 0),
            "missing": run.counts.get("missing", 0),
            "contradictory": run.counts.get("contradictory", 0),
        }
        for run in runs
    ]
    display(spark.createDataFrame(rows))
else:
    for run in runs:
        print(f"{run.name}: {run.title}")
