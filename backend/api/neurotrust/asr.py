import logging
from fastapi import APIRouter, Request

from backend.api.thevoice.asr import handle_asr

router = APIRouter()
log = logging.getLogger("crownland.neurotrust.asr")
BOT_NAME = "neurotrust"


@router.post("/asr")
async def post_asr(request: Request):
    return await handle_asr(request, bot_name=BOT_NAME, logger=log)
