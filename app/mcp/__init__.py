"""MCP Server / Client 子系统。"""
from app.mcp.client import MCPClient, MCPToolAdapter, build_mcp_registry

__all__ = ["MCPClient", "MCPToolAdapter", "build_mcp_registry"]
