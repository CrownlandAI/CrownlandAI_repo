# backend/api/thevoice/asr.py
import logging, inspect
from fastapi import APIRouter, Request, HTTPException
from backend.core.paths import USE_ASR_STUB

log = logging.getLogger("crownland.asr")
router = APIRouter()

try:
    if USE_ASR_STUB:
        from backend.core.asr_stub import transcribe_webm as _transcribe  # type: ignore
    else:
        from backend.api.thevoice.asr_prod import transcribe_webm as _transcribe  # type: ignore
except Exception as e:
    log.warning("ASR prod import failed (%s) – falling back to stub", e)
    from backend.core.asr_stub import transcribe_webm as _transcribe  # type: ignore

async def _maybe_transcribe(blob: bytes) -> str:
    try:
        res = _transcribe(blob)
        if inspect.isawaitable(res):
            return await res  # prod (async)
        return str(res or "")  # stub (sync)
    except Exception as e:
        # 👇 Fallback: wenn prod crasht (z.B. ffmpeg fehlt), nutze stub statt 500
        log.exception("ASR execution failed; falling back to stub")
        try:
            from backend.core.asr_stub import transcribe_webm as _stub  # type: ignore
            return _stub(blob)
        except Exception:
            raise HTTPException(status_code=500, detail=f"ASR failed: {e}")

@router.post("/asr")
async def post_asr(request: Request):
    ct = (request.headers.get("content-type") or "").lower()
    # Browser senden oft "audio/webm;codecs=opus"
    if "audio/webm" not in ct:
        log.warning("ASR: unexpected Content-Type %r (proceeding anyway)", ct)
    body = await request.body()
    if not body or len(body) < 2048:
        raise HTTPException(status_code=422, detail="Empty or too short audio")
    text = await _maybe_transcribe(body)
    return {"text": text}
