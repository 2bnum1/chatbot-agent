"""FastAPI 依赖注入。"""
from __future__ import annotations

from functools import lru_cache

from app.agent.checkpoint import get_checkpointer
from app.agent.graph import build_agent_graph
from app.core.config import get_settings
from app.llm import LLMClient
from app.tools.registry import get_tool_registry


@lru_cache(maxsize=1)
def get_llm_client() -> LLMClient:
    return LLMClient(get_settings())


@lru_cache(maxsize=1)
def get_graph():
    return build_agent_graph(get_llm_client(), get_tool_registry(), get_checkpointer(), get_settings())
