"""RAG 检索与文档管理接口。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import DocumentRecord
from app.database.session import get_db
from app.rag.pipeline import get_rag_pipeline
from app.security.auth import AuthUser, get_current_user

router = APIRouter(prefix="/api/v1/rag", tags=["rag"])


class RAGQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)
    strategy: str = "hybrid_rerank"
    history: list[str] = Field(default_factory=list)


class IngestTextRequest(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    text: str = Field(min_length=1)


@router.post("/query")
def rag_query(req: RAGQueryRequest, _user: AuthUser = Depends(get_current_user)):
    pipeline = get_rag_pipeline()
    results = pipeline.retrieve(req.query, top_k=req.top_k, strategy=req.strategy, history=req.history)
    context, citations = pipeline.build_context(results)
    return {"query": req.query, "strategy": req.strategy, "results": [r.to_dict() for r in results], "citations": citations, "context": context}


@router.get("/documents")
def list_documents(db: Session = Depends(get_db), _user: AuthUser = Depends(get_current_user)):
    records = list(db.scalars(select(DocumentRecord).order_by(DocumentRecord.name)))
    return [
        {"id": r.id, "name": r.name, "version": r.version, "chunks": r.chunks_count, "status": r.status, "content_hash": r.content_hash}
        for r in records
    ]


@router.post("/documents/ingest-text")
def ingest_text(req: IngestTextRequest, _user: AuthUser = Depends(get_current_user)):
    return get_rag_pipeline().ingest_text(req.name, req.text, incremental=True)
