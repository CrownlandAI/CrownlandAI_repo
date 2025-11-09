#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: $0 <bot-name>" >&2
  exit 64
fi

BOT="$1"
PROJECT_ROOT="/home/ubuntu/CrownlandAI_new"
export TARGET_BOT="$BOT"
PYTHON_BIN="$PROJECT_ROOT/venv/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "[WARN] venv python missing at $PYTHON_BIN, falling back to system python" >&2
  PYTHON_BIN="$(command -v python3)"
fi

cd "$PROJECT_ROOT"
if [ -f config/.env ]; then
  set -a
  . config/.env
  set +a
fi

set -a
eval "$("$PYTHON_BIN" - <<'PY'
import os, shlex
from pathlib import Path
from backend.core.paths import get_bot_paths, get_embeddings_dir

bot = os.environ["TARGET_BOT"]
bp = get_bot_paths(bot)
vec_dir = get_embeddings_dir(bot)
paths = {
    "PROMPTS_DIR": bp.prompts_dir,
    "SYSTEM_PROMPT": bp.systemprompt,
    "PERSONA_PROFILE": bp.persona_profile,
    "HASH_FILE": bp.hashes_file,
    "VOICE_MAP": bp.voice_map,
    "EMBEDDINGS_INDEX": bp.embeddings_index,
    "EMBEDDING_PLAN": bp.embedding_plan,
    "VECTORSTORE_DIR": vec_dir,
    "STATUS_FILE": bp.prompts_dir.parent / ".status",
}
for key, value in paths.items():
    if value is None:
        continue
    print(f"{key}={shlex.quote(str(value))}")
PY
)"
set +a

"$PYTHON_BIN" - <<'PY'
import sys
from importlib.metadata import PackageNotFoundError, version
from packaging.version import Version

required = Version("2.6.0")
try:
    installed = Version(version("openai"))
except PackageNotFoundError:
    print("[FAIL] openai package not installed; run `pip install -e .[prod]` or `pip install -e .[dev]` to pull in openai>=2.6.0.", file=sys.stderr)
    sys.exit(15)
if installed < required:
    print(f"[FAIL] openai package version {installed} detected; upgrade to openai>={required} to unlock GPT-5 support.", file=sys.stderr)
    sys.exit(15)
print(f"[preflight] openai package version OK ({installed})")
PY

PIDFILE="/run/crownland/$BOT.pid"

BOT_PORT_VAR="PORT_${BOT^^}"
BOT_PORT_VALUE="${!BOT_PORT_VAR:-}"
if [[ -n "$BOT_PORT_VALUE" ]]; then
  PORT="$BOT_PORT_VALUE"
else
  PORT="${PORT:-8002}"
fi
export PORT

echo "[PRE] Starting preflight for bot: $BOT"

if [[ ! -f "$STATUS_FILE" ]]; then
  echo "[FAIL] .status file not found – aborting."
  exit 1
fi
if [[ "$(tr -d '\r\n' < "$STATUS_FILE")" != "ready" ]]; then
  echo "[FAIL] .status is not 'ready' – aborting."
  exit 1
fi

PIDS=$(lsof -ti TCP:$PORT || true)
if [[ -n "$PIDS" ]]; then
  echo "[AZM] 🛑 Port $PORT in use by PID(s): $PIDS – terminating"
  while read -r pid; do
    [[ -z "$pid" ]] && continue
    kill -9 "$pid" 2>/dev/null || true
  done <<< "$PIDS"
  sleep 1
fi

if [[ -f "$PIDFILE" ]]; then
  OLD=$(cat "$PIDFILE" || true)
  if [[ -n "${OLD:-}" && ! -d "/proc/$OLD" ]]; then
    echo "[INFO] Removing stale PID file: $PIDFILE"
    rm -f "$PIDFILE"
  fi
fi

check_file() {
  if [[ ! -s "$1" ]]; then
    echo "[FAIL] Required file missing or empty: $1"
    exit 1
  fi
}

check_file "$SYSTEM_PROMPT"
check_file "$PERSONA_PROFILE"
check_file "$EMBEDDINGS_INDEX"
check_file "$VOICE_MAP"
check_file "$HASH_FILE"

"$PYTHON_BIN" - <<'PY'
import os, sys, yaml, hashlib

hash_file = os.environ["HASH_FILE"]
with open(hash_file, "r", encoding="utf-8") as fh:
    hashes = yaml.safe_load(fh) or {}

required = {
    "systemprompt_sha256": os.environ["SYSTEM_PROMPT"],
    "persona_profile_sha256": os.environ["PERSONA_PROFILE"],
    "voice_map_sha256": os.environ["VOICE_MAP"],
    "embedding_index_sha256": os.environ["EMBEDDINGS_INDEX"],
}

missing = [key for key in required if key not in hashes or not hashes[key]]
if missing:
    print(f"[preflight] MISSING HASH KEYS: {missing}", file=sys.stderr)
    sys.exit(13)

def shasum(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

bad = []
for key, path in required.items():
    got = shasum(path)
    exp = hashes[key]
    if got != exp:
        bad.append((path, got, exp))

if bad:
    for p, got, exp in bad:
        print(f"[preflight] HASH MISMATCH: {p}\n got={got}\n exp={exp}", file=sys.stderr)
    sys.exit(12)

print("[preflight] hash check: OK")
PY

"$PYTHON_BIN" - <<'PY'
import os, sys
from backend.core import embeddings

bot = os.environ["TARGET_BOT"]
if not embeddings.ensure_store(bot):
    print(f"[FAIL] Unable to ensure FAISS store for bot={bot}", file=sys.stderr)
    sys.exit(16)
print("[preflight] embeddings.ensure_store: OK")
PY

check_file "$VECTORSTORE_DIR/all/faiss.index"
check_file "$VECTORSTORE_DIR/all/meta.json"

"$PYTHON_BIN" - <<'PY'
import sys, json
from pydantic import BaseModel, ValidationError

class SunArticle(BaseModel):
    headline: str
    subheadline: str
    body: str

sample = {"headline": "Test", "subheadline": "Check", "body": "Content"}
try:
    SunArticle(**sample)
    print("[preflight] SunArticle schema check: OK")
except ValidationError as e:
    print(f"[FAIL] SunArticle schema invalid: {e}", file=sys.stderr)
    sys.exit(14)
PY

echo "[PRE] ✅ All preflight checks passed for bot: $BOT"
exit 0
