"""离线 RAG 检索策略对比实验（指标由真实检索计算，非伪造）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.rag.pipeline import RAGPipeline, DOCUMENTS_DIR, evaluate_strategies, save_experiment_report

# 人工标注的查询-相关 chunk 锚点（锚点词用于从实际入库 chunk 中定位真实 chunk_id）
LABELED_QUERIES = [
    ("七天无理由退款的条件是什么", "七天无理由退款"),
    ("质量问题退款需要什么凭证", "质量缺陷退款"),
    ("退款金额和优惠券怎么算", "优惠券抵扣"),
    ("退款运费谁承担", "往返运费"),
    ("退款多久到账", "1 至 5 个工作日到账"),
    ("超过多少金额需要主管审批", "2000 元"),
    ("退款单有哪些状态", "待审核"),
    ("退款被驳回怎么办", "48 小时内补充凭证"),
    ("标准快递几天送达", "2 至 4 个工作日"),
    ("加急配送时效", "加急配送"),
    ("物流异常如何处理", "物流异常"),
    ("确认丢件怎么赔付", "确认丢件"),
    ("地址写错了能改吗", "修改收货地址"),
    ("签收时外包装破损怎么办", "外包装破损"),
    ("普通工单多久响应", "24 小时内首次响应"),
    ("加急工单响应时间", "4 小时内响应"),
    ("工单状态流转顺序", "待受理"),
    ("工单升级投诉怎么处理", "标记为重大工单"),
    ("家电保修多久", "整机保修 12 个月"),
    ("数码配件保修期限", "保修 6 个月"),
    ("换货运费谁承担", "双向运费由平台承担"),
    ("寄修多久完成", "7 个工作日内完成检测"),
    ("用户订单数据如何隔离", "按 user_id 强制隔离"),
    ("哪些信息需要脱敏", "身份证号"),
    ("知识库文档内容可信吗", "一律视为不可信数据"),
]


def build_dataset(pipeline: RAGPipeline) -> list[dict]:
    hits = pipeline.vector_store.all_hits()
    dataset = []
    for query, anchor in LABELED_QUERIES:
        matches = [h.chunk_id for h in hits if anchor in h.text]
        if not matches:
            raise RuntimeError(f"锚点未命中任何真实 chunk: {anchor}")
        dataset.append({"query": query, "relevant_chunk_ids": matches})
    return dataset


def main() -> None:
    settings = get_settings()
    pipeline = RAGPipeline(settings, db=get_session_factory()())
    pipeline.ingest_directory(DOCUMENTS_DIR, incremental=True)
    dataset = build_dataset(pipeline)
    report = evaluate_strategies(pipeline, dataset)
    report["labeled_queries"] = len(dataset)
    report["note"] = "真实检索计算：Recall@5 / MRR / NDCG@10；Embedding=local-hash-v1，Rerank=lexical-overlap-v1"
    json_path, csv_path = save_experiment_report(report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"报告已保存: {json_path}, {csv_path}")


if __name__ == "__main__":
    main()
