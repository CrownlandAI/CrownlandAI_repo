from fastapi import APIRouter, HTTPException

router = APIRouter()

@router.post("/replay")
def replay_legacy():
    # Explicitly mark legacy endpoint as removed
    raise HTTPException(status_code=410, detail="/api/thevoice/replay is deprecated. Use session logs and batch tools instead.")

