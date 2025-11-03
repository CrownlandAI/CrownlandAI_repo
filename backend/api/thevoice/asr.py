# backend/api/thevoice/asr.py
import logging

from fastapi import APIRouter, HTTPException, Request

from backend.core.asr import get_active_backend_name, transcribe_audio
from scripts import log_session

log = logging.getLogger("crownland.asr")
router = APIRouter()
BOT_NAME = "thevoice"


async def handle_asr(request: Request, *, bot_name: str = BOT_NAME, logger: logging.Logger = log) -> dict:
    ct = (request.headers.get("content-type") or "").lower()
    # Browser senden oft "audio/webm;codecs=opus"
    if "audio/webm" not in ct:
        logger.warning("ASR: unexpected Content-Type %r (proceeding anyway)", ct)

    body = await request.body()
    if not body or len(body) < 2048:
        raise HTTPException(status_code=422, detail="Empty or too short audio")

    session_id = log_session.extract_session_id(request)
    backend_name = get_active_backend_name()

    try:
        result = await transcribe_audio(body, session_id=session_id)
    except Exception as exc:
        logger.exception("ASR backend %s failed", backend_name)
        raise HTTPException(status_code=502, detail="ASR backend unavailable") from exc

    text = (result.text or "").strip()

    # Telemetry: ASR result (best-effort)
    try:
        log_session.log_event(
            bot_name,
            session_id,
            {
                "type": "asr_result",
                "bytes": len(body) if isinstance(body, (bytes, bytearray)) else None,
                "text_preview": text[:240],
                "chars": len(text),
                "backend": result.backend,
                "backend_model": result.model,
                "chunks": result.chunk_count,
                "processing_ms": result.latency_ms,
                "api_latency_ms": result.api_latency_ms,
                "duration_seconds": result.duration_seconds,
                "cost_usd": result.cost_usd,
                "retries": result.retries,
                "source_format": result.source_format,
            },
        )
    except Exception:
        pass

    return {"text": text}


@router.post("/asr")
async def post_asr(request: Request):
    return await handle_asr(request, bot_name=BOT_NAME, logger=log)
