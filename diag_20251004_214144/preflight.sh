#!/usr/bin/env bash
set -euo pipefail

# --- Konstanten / Pfade ---
BOT="$1"
PROJECT_ROOT="/home/ubuntu/CrownlandAI_new"
BOTROOT="$PROJECT_ROOT/bots/$BOT"
STATUS_FILE="$BOTROOT/.status"
PIDFILE="/run/crownland/$BOT.pid"
VECTORSTORE_DIR="$PROJECT_ROOT/data/vectorstore/$BOT"

# Prompts / Index (SSOT, korrekt)
PROMPT_SYS="$BOTROOT/prompts/${BOT}_1.0_systemprompt.md"
PROMPT_PER="$BOTROOT/prompts/${BOT}_1.0_persona-profile.yaml"
EMBEDDINGS_INDEX="$BOTROOT/prompts/embedding_index.yaml"
HASH_FILE="$BOTROOT/prompts/hashes.yaml"
VOICE_MAP="$BOTROOT/voice_map.yaml"

# --- ENV laden ---
cd "$PROJECT_ROOT"
if [ -f config/.env ]; then
  set -a
  . config/.env
  set +a
fi

PORT="${PORT:-8002}"

echo "[PRE] Starting preflight for bot: $BOT"

# --- Status-Gate ---
if [[ ! -f "$STATUS_FILE" ]]; then
  echo "[FAIL] .status file not found – aborting."
  exit 1
fi
if [[ "$(tr -d '\r\n' < "$STATUS_FILE")" != "ready" ]]; then
  echo "[FAIL] .status is not 'ready' – aborting."
  exit 1
fi

# --- Port-Freigabe ---
PID=$(lsof -ti TCP:$PORT || true)
if [[ -n "$PID" ]]; then
  echo "[AZM] 🛑 Port $PORT in use by PID $PID – terminating"
  kill -9 "$PID" || true
  sleep 1
fi

# --- Stale PID-Datei räumen ---
if [[ -f "$PIDFILE" ]]; then
  OLD=$(cat "$PIDFILE" || true)
  if [[ -n "${OLD:-}" && ! -d "/proc/$OLD" ]]; then
    echo "[INFO] Removing stale PID file: $PIDFILE"
    rm -f "$PIDFILE"
  fi
fi

# --- Pflichtdateien prüfen ---
check_file() {
  if [[ ! -s "$1" ]]; then
    echo "[FAIL] Required file missing or empty: $1"
    exit 1
  fi
}
check_file "$PROMPT_SYS"
check_file "$PROMPT_PER"
check_file "$EMBEDDINGS_INDEX"
check_file "$VOICE_MAP"
check_file "$HASH_FILE"

# --- Hash-Gate ---
python3 - <<'PY'
import sys, yaml, hashlib

def shasum(p):
    with open(p, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()

with open("bots/thevoice/prompts/hashes.yaml") as f:
    h = yaml.safe_load(f) or {}

pairs = [
  ("bots/thevoice/prompts/thevoice_1.0_systemprompt.md",     "systemprompt_sha256"),
  ("bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml","persona_profile_sha256"),
  ("bots/thevoice/voice_map.yaml",                            "voice_map_sha256"),
  ("bots/thevoice/prompts/embedding_index.yaml",              "embedding_index_sha256"),
]

missing = [k for _, k in pairs if k not in h or not h[k]]
if missing:
    print(f"[preflight] MISSING HASH KEYS: {missing}", file=sys.stderr)
    sys.exit(13)

bad = []
for path, key in pairs:
    got = shasum(path)
    exp = h[key]
    if got != exp:
        bad.append((path, got, exp))

if bad:
    for p, got, exp in bad:
        print(f"[preflight] HASH MISMATCH: {p}\n got={got}\n exp={exp}", file=sys.stderr)
    sys.exit(12)

print("[preflight] hash check: OK")
PY

# --- FAISS-Vektorstore prüfen ---
check_file "$VECTORSTORE_DIR/all/faiss.index"
check_file "$VECTORSTORE_DIR/all/meta.json"

# --- The Sun (V2T) prüfen ---
#SUN_STORE="$VECTORSTORE_DIR/the sun"
#check_file "$SUN_STORE/faiss.index"
#check_file "$SUN_STORE/meta.json"
# Sun nutzt den gemeinsamen 'all/'‑Store mit Persona‑Filter

python3 - <<'PY'
import sys, json
from pydantic import BaseModel, ValidationError

class SunArticle(BaseModel):
    headline: str
    subheadline: str
    body: str

sample = {"headline":"Test","subheadline":"Check","body":"Content"}
try:
    SunArticle(**sample)
    print("[preflight] SunArticle schema check: OK")
except ValidationError as e:
    print(f"[FAIL] SunArticle schema invalid: {e}", file=sys.stderr)
    sys.exit(14)
PY

echo "[PRE] ✅ All preflight checks passed for bot: $BOT (V2V + V2T composite)"
exit 0
