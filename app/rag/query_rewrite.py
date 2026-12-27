"""Query Rewrite：口语化/指代消解 + 同义词扩展（离线确定性，可选 LLM 改写）。"""
from __future__ import annotations

from app.llm import LLMClient, LLMMessage, LLMRequest

SYNONYMS = {
    "退钱": "退款",
    "退货退款": "退款 退货 流程",
    "钱什么时候到": "退款 到账 时效",
    "几天到": "配送 时效",
    "多久到": "配送 时效",
    "快递": "物流",
    "地址写错": "修改收货地址",
    "换地址": "修改收货地址",
    "坏了": "质量问题 故障",
    "不想要了": "七天无理由退款",
}
FOLLOWUP_MARKERS = ("它", "这个", "那个", "上面", "刚才", "请问呢", "那", "还有")


class QueryRewriter:
    def __init__(self, llm_client: LLMClient | None = None, use_llm: bool = False):
        self.llm_client = llm_client
        self.use_llm = use_llm and llm_client is not None

    def rewrite(self, query: str, history: list[str] | None = None) -> str:
        if self.use_llm and self.llm_client:
            prompt = (
                "将用户问题改写为适合知识库检索的独立查询，只输出改写后的问题，不要解释。\n"
                f"历史对话：{'; '.join((history or [])[-3:])}\n当前问题：{query}"
            )
            resp = self.llm_client.complete(
                LLMRequest(
                    messages=[LLMMessage(role="user", content=prompt)],
                    extra={"mock_content": query},
                )
            )
            return resp.content.strip() or query
        text = query.strip()
        expanded = [text]
        for src, dst in SYNONYMS.items():
            if src in text:
                expanded.append(dst)
        if history and any(marker in text for marker in FOLLOWUP_MARKERS):
            expanded.append(history[-1][:120])
        return " ".join(dict.fromkeys(expanded))
