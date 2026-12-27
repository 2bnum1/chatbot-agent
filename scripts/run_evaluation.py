"""运行可复现离线评测并输出 JSON/CSV 结果与 Markdown 报告。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.evaluation.runner import EVAL_DIR, run_evaluation

CASES_PATH = EVAL_DIR / "eval_cases.json"


def main() -> None:
    data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    summary = run_evaluation(data["cases"], settings=get_settings())
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    rag = json.loads((EVAL_DIR / "rag_experiment.json").read_text(encoding="utf-8"))
    lines = [
        "# Agent 离线评测报告（真实运行生成）",
        "",
        f"- 生成时间：{summary['generated_at']}",
        f"- 评测用例数：{summary['case_count']}（seed={summary['seed']}，模拟数据）",
        f"- 模型供应商：{summary['provider']} / {summary['model']}",
        f"- 说明：{summary['notice']}",
        "",
        "## Agent 指标",
        "",
        "| 指标 | 结果 |",
        "| --- | --- |",
    ]
    for key, value in summary.items():
        if isinstance(value, (int, float)):
            lines.append(f"| {key} | {value} |")
    lines += [
        "",
        "## RAG 检索策略对比（真实检索计算）",
        "",
        "| 策略 | Recall@5 | MRR | NDCG@10 |",
        "| --- | --- | --- | --- |",
    ]
    for strategy, metrics in rag["strategies"].items():
        lines.append(f"| {strategy} | {metrics['Recall@5']} | {metrics['MRR']} | {metrics['NDCG@10']} |")
    lines.append("")
    report_path = EVAL_DIR / "eval_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告已保存: {EVAL_DIR / 'eval_results.json'}, {EVAL_DIR / 'eval_results.csv'}, {report_path}")


if __name__ == "__main__":
    main()
