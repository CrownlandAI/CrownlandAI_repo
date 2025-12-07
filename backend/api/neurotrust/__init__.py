from fastapi import APIRouter

from .ws_dialog import ws_router_dialog
from .asr import router as asr_router

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok", "service": "neurotrust"}


router.include_router(ws_router_dialog)
router.include_router(asr_router)


__all__ = ["router"]
