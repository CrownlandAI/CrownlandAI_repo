#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: $0 <bot-name|all>" >&2
  exit 64
fi

BOT="$1"
PROJECT_ROOT="/home/ubuntu/CrownlandAI_new"

# Support bulk validation across all bots defined in system_map.yaml
if [[ "$BOT" == "all" || "$BOT" == "--all" ]]; then
  PYTHON_BIN="$PROJECT_ROOT/venv/bin/python"
  if [[ ! -x "$PYTHON_BIN" ]]; then
    PYTHON_BIN="$(command -v python3)"
  fi
  mapfile -t BOT_LIST < <("$PYTHON_BIN" - <<'PY'
from backend.core.paths import list_bot_names
for name in list_bot_names():
    print(name)
PY
)
  if [[ ${#BOT_LIST[@]} -eq 0 ]]; then
    echo "[FAIL] No bots discovered in system_map.yaml" >&2
    exit 65
  fi
  for b in "${BOT_LIST[@]}"; do
    echo "[PRE] Running preflight for bot: $b"
    "$0" "$b"
  done
  exit 0
fi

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
    "FALLBACKS_DIR": bp.fallbacks_dir,
    "PRELOADS_DIR": bp.preloads_dir,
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
    print(f"[FAIL] openai package version {installed} detected; upgrade to openai>={required} to ensure Responses/GPT-5 compatibility.", file=sys.stderr)
    sys.exit(15)
print(f"[preflight] openai package version OK ({installed})")
PY

"$PYTHON_BIN" - <<'PY'
import os, sys
from backend.core.bots.blueprint import BlueprintValidationError, load_bot_blueprint

bot = os.environ["TARGET_BOT"]
try:
    bp = load_bot_blueprint(bot, require_ready=True, check_files=True)
    print(f"[preflight] blueprint validated for {bp.slug}")
except BlueprintValidationError as exc:
    print(f"[FAIL] {exc}", file=sys.stderr)
    sys.exit(11)
PY

TARGET_MODEL="$("$PYTHON_BIN" - <<'PY'
import sys, yaml
from pathlib import Path

path = Path("runbook/model_target.yaml")
if not path.exists():
    print("[FAIL] runbook/model_target.yaml missing", file=sys.stderr)
    sys.exit(17)
data = yaml.safe_load(path.read_text()) or {}
expected = str(data.get("expected_model", "")).strip()
if not expected:
    print("[FAIL] expected_model missing in runbook/model_target.yaml", file=sys.stderr)
    sys.exit(17)
sys.stdout.write(expected)
PY
)"

ENV_MODEL="${OPENAI_MODEL:-}"
if [[ -z "$ENV_MODEL" ]]; then
  echo "[FAIL] OPENAI_MODEL is not set but runbook expects '$TARGET_MODEL'." >&2
  exit 17
fi
if [[ "$ENV_MODEL" != "$TARGET_MODEL" ]]; then
  echo "[FAIL] OPENAI_MODEL mismatch: env='$ENV_MODEL' runbook/model_target.yaml='$TARGET_MODEL'" >&2
  exit 17
fi
echo "[preflight] model check OK (OPENAI_MODEL=$ENV_MODEL)"

WEB_SEARCH_TOGGLE="${ENABLE_OPENAI_WEB_SEARCH:-}"
if [[ "${WEB_SEARCH_TOGGLE,,}" =~ ^(1|true|yes|on)$ ]]; then
  RESPONSES_OVERRIDE="${OPENAI_USE_RESPONSES:-}"
  SEARCH_MODEL="${OPENAI_RESEARCH_MODEL:-$ENV_MODEL}"
  if [[ ! "${RESPONSES_OVERRIDE,,}" =~ ^(1|true|yes|on)$ && ! "${SEARCH_MODEL,,}" =~ ^gpt-5 ]]; then
    echo "[WARN] Web search enabled but neither OPENAI_USE_RESPONSES=1 nor a GPT-5 research model is configured; requests may ignore web_search tooling." >&2
  fi
fi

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

check_dir_if_set() {
  local path="$1"
  local label="$2"
  if [[ -z "${path:-}" ]]; then
    return
  fi
  if [[ ! -d "$path" ]]; then
    echo "[FAIL] Required directory missing: $path (${label})"
    exit 1
  fi
}

check_file "$SYSTEM_PROMPT"
check_file "$PERSONA_PROFILE"
check_file "$EMBEDDINGS_INDEX"
check_file "$VOICE_MAP"
check_file "$HASH_FILE"
check_dir_if_set "${FALLBACKS_DIR:-}" "fallbacks_dir"
check_dir_if_set "${PRELOADS_DIR:-}" "preloads_dir"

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
