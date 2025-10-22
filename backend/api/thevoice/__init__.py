# backend/api/thevoice/__init__.py
from fastapi import APIRouter

from .ws_dialog import ws_router_dialog
from .ws_preload import ws_router_preload
from .ws_stream import ws_router_stream
from .persona_handler import router_persona
from .asr import router as asr_router
from .answer import router as answer_router
from .preload_http import router as preload_http_router
from .sun_preview import router as sun_preview_router
from .diag import router as diag_router
from .replay_legacy import router as replay_legacy_router

# optionaler Statusblick auf Embeddings
from backend.core.embeddings import load_index as load_embedding_index
from backend.core.paths import EMBEDDINGS_DIR

router = APIRouter()

# Status
@router.get("/health")
def health():
    return {"status": "ok", "service": "crownland"}

@router.get("/state")
def state():
    try:
        idx = load_embedding_index()
        return {"embeddings": {"bound": True, "index": idx, "store": str(EMBEDDINGS_DIR)}}
    except Exception as e:
        return {"embeddings": {"bound": False, "error": str(e)}}

# API‑Routen
router.include_router(ws_router_dialog)
router.include_router(ws_router_preload)
router.include_router(ws_router_stream)
router.include_router(router_persona)
router.include_router(asr_router)
router.include_router(answer_router)
router.include_router(preload_http_router)
router.include_router(sun_preview_router)
router.include_router(diag_router)
router.include_router(replay_legacy_router)


__all__ = ["router"]
