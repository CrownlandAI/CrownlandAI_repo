from fastapi import APIRouter
from pydantic import BaseModel
import time

router = APIRouter()
APP_NAME = "crownland-new"

class InterruptRequest(BaseModel):
    session_id: str | None = None
    reason: str | None = None

@router.post("/interrupt")
async def interrupt(req: InterruptRequest):
    return {
        "type": "interrupt_ack",
        "service": APP_NAME,
        "session_id": req.session_id,
        "reason": req.reason or "user",
        "ts": time.time(),
    }
