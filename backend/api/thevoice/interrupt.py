from fastapi import APIRouter
import time

from backend.api.schemas import InterruptRequest

router = APIRouter()
APP_NAME = "crownland-new"

@router.post("/interrupt")
async def interrupt(req: InterruptRequest):
    return {
        "type": "interrupt_ack",
        "service": APP_NAME,
        "session_id": req.session_id,
        "reason": req.reason or "user",
        "ts": time.time(),
    }
