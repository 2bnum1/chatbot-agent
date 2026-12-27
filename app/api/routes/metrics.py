"""Prometheus 指标端点。"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response

from app.observability.metrics import render_metrics

router = APIRouter(tags=["observability"])


@router.get("/metrics")
def prometheus_metrics() -> Response:
    data, content_type = render_metrics()
    return Response(content=data, media_type=content_type)
