from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend.core.guards.ethics import embedding_guard
from backend.core import embeddings

router = APIRouter()


@router.get("/diag/rag")
def diag_rag(
    question: str = Query(..., min_length=3),
    persona: str = Query("sun"),
    top_k: int = Query(6, ge=1, le=20),
):
    try:
        guard_result = embedding_guard(question, bot="thevoice")
        q = guard_result.text or (question or "").strip()
        info = embeddings.debug_retrieve(q, persona, top_k=top_k)
        return info
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"diag_failed: {e}")
