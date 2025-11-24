from fastapi import APIRouter, HTTPException, Query
from backend.core.guards.ethics import embedding_guard
from backend.core.embeddings import select_chunks, get_context
from backend.core.llm.response import generate_sun_article

router = APIRouter()

@router.get("/sun/preview")
async def sun_preview(question: str = Query(..., min_length=3)):
    guard_result = embedding_guard(question, bot="thevoice")
    q = guard_result.text or (question or "").strip()
    chunks = select_chunks(q, "sun", top_k=8)
    ctx = get_context(chunks)
    try:
        art = generate_sun_article(q, ctx)
        return art.model_dump() if hasattr(art, "model_dump") else art
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"preview_failed: {e}")
