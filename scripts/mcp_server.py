"""MCP Server 独立启动入口（stdio 传输，由 MCP Client 拉起）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.mcp.server import main

if __name__ == "__main__":
    main()
