"""运行可复现离线评测并输出 JSON/CSV 结果与 Markdown 报告。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings, get_settings
from app.evaluation.runner import EVAL_DIR, run_evaluation

CASES_PATH = EVAL_DIR / "eval_cases.json"


def main() -> None:
    parser = argparse.ArgumentParser(description="运行可复现离线评测")
    parser.add_argument("--live", action="store_true", help="使用 .env 中的真实 LLM 供应商运行评测（会消耗 API 额度）")
    parser.add_argument("--limit", type=int, default=0, help="仅运行前 N 条用例（0 表示全部）")
    parser.add_argument("--out-dir", type=str, default="", help="结果输出目录（live 模式默认 data/evaluation/live_eval）")
    args = parser.parse_args()
    out_dir = Path(args.out_dir) if args.out_dir else (EVAL_DIR / "live_eval" if args.live else EVAL_DIR)
    base = get_settings()
    settings = base if args.live else Settings(
        LLM_PROVIDER="mock", LLM_API_KEY="", LLM_MODEL="mock-agent-v1",
        EVAL_SEED=base.EVAL_SEED, LLM_COST_PER_1K_TOKENS=base.LLM_COST_PER_1K_TOKENS,
    )
    data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    cases = data["cases"][: args.limit] if args.limit > 0 else data["cases"]
    summary = run_evaluation(cases, settings=settings, out_dir=out_dir)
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
    report_path = out_dir / "eval_report.md"
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告已保存: {out_dir / 'eval_results.json'}, {out_dir / 'eval_results.csv'}, {report_path}")


if __name__ == "__main__":
    main()
