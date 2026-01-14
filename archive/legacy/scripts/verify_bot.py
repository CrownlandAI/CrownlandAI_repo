#!/usr/bin/env python3
import os
import sys
import requests
import socket
import subprocess
from pathlib import Path
import websocket
from dotenv import load_dotenv
import psutil
import yaml

sys.path.insert(0, str(Path.home() / "CrownlandAI_new"))

def fail(msg):
    print(f"[FAIL] {msg}")
    sys.exit(1)

def ok(msg):
    print(f"[OK] {msg}")

if len(sys.argv) != 2:
    fail("Usage: python3 verify_bot.py <botname>")
BOT = sys.argv[1]
ROOT = Path.home() / "CrownlandAI_new"
BOTROOT = ROOT / "bots" / BOT
DATAROOT = ROOT / "data"
PORT = 8002
API = f"http://localhost:{PORT}/api/{BOT}"
GOVERNANCE_ROOT = ROOT / "docs" / "2025 11 14 CAI NEW governance docs & more"
LEGACY_GOVERNANCE_ROOT = ROOT / "docs" / "governance"


def governance_file(name: str) -> Path:
    """Return governance artefact path, preferring the 2025-11-14 drop with legacy fallback."""

    for base in (GOVERNANCE_ROOT, LEGACY_GOVERNANCE_ROOT):
        candidate = base / name
        if candidate.exists():
            return candidate
    return GOVERNANCE_ROOT / name

# ENV laden
dotenv_path = ROOT / "config" / ".env"
if dotenv_path.exists():
    load_dotenv(dotenv_path)
else:
    fail(f".env file not found at expected path: {dotenv_path}")

if "ELEVENLABS_API_KEY" not in os.environ:
    key = os.getenv("ELEVENLABS_API_KEY")
    if key:
        os.environ["ELEVENLABS_API_KEY"] = key
    else:
        fail("ELEVENLABS_API_KEY not set in environment or .env")

# 0. io_mode prüfen
botprofile = BOTROOT / "prompts" / f"{BOT}_1.0_botprofile.yaml"
if not botprofile.exists():
    fail(f"botprofile not found: {botprofile}")
bp = yaml.safe_load(botprofile.read_text())
iomode = bp.get("io_mode")
if iomode != "composite":
    fail(f"io_mode is not 'composite': {iomode}")
ok("io_mode = composite")

# 1. Status
status_path = BOTROOT / ".status"
if not status_path.exists() or status_path.read_text().strip() != "ready":
    fail(".status is not ready")
ok("Bot status: ready")

# 2. Port
try:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(('localhost', PORT)) == 0:
            ok(f"Port {PORT} is active and responding (expected)")
        else:
            fail(f"Port {PORT} not responding")
except Exception as e:
    fail(f"Port check failed: {e}")

try:
    found = False
    for conn in psutil.net_connections(kind="inet"):
        if conn.laddr.port == PORT and conn.status == "LISTEN":
            found = True
            pid = conn.pid
            if pid is None:
                ok(f"Port {PORT} is in use, but PID unknown — assuming system context")
                continue
            proc = psutil.Process(pid)
            name = proc.name().lower()
            cmdline = " ".join(proc.cmdline()).lower()
            if "gunicorn" in name or "uvicorn" in cmdline:
                ok(f"Port {PORT} held by trusted process: {name} (PID {pid})")
            else:
                fail(f"Port {PORT} held by unknown process: {name} (PID {pid})")
    if not found:
        fail(f"Port {PORT} not found in LISTEN state")
except Exception as e:
    fail(f"Process check on port {PORT} failed: {e}")

# 3. Systemd
result = subprocess.run(["systemctl", "is-active", "--quiet", f"crownland@{BOT}.service"])
if result.returncode == 0:
    ok(f"Systemd confirms crownland@{BOT}.service is active")
else:
    fail(f"Systemd reports crownland@{BOT}.service is not active")

# 4. Dateien
required_files = {
    "CORE_CHARTER": governance_file("crownlandai_core_charter_2025_1.md"),
    "CAB": governance_file("crownlandai_architecture_blueprint_2025_1.md"),
    "ETHICS": governance_file("crownlandai_ethics_calculus_2025_1.md"),
    "BEHAVIOUR": governance_file("crownlandai_behaviour_protocol_2025_2.md"),
    "INTEGRITY": governance_file("crownlandai_integrity_framework_2025_1.md"),
    "SYSTEMPROMPT": BOTROOT / "prompts" / f"{BOT}_1.0_systemprompt.md"
}
SYSTEMPROMPT_MIN_SIZE = 5120

for label, path in required_files.items():
    if not path.exists():
        fail(f"Required file missing: {label} → {path}")
    if path.stat().st_size == 0:
        fail(f"File exists but is empty: {label}")
    if label == "SYSTEMPROMPT" and path.stat().st_size < SYSTEMPROMPT_MIN_SIZE:
        fail(f"Systemprompt is too small (< 5 KB): {path}")
    ok(f"{label} file verified.")

# 5. Embeddings
embedding_path = DATAROOT / "vectorstore" / BOT
index_file = BOTROOT / "prompts" / "embedding_index.yaml"
if not index_file.exists() or index_file.stat().st_size == 0:
    fail("Embedding index missing or empty")
ok("Embedding index present")

# Check: all/ mandatory
if not (embedding_path / "all/faiss.index").exists():
    fail("Missing faiss.index in all/")
if not (embedding_path / "all/meta.json").exists():
    fail("Missing meta.json in all/")
ok("Vectorstore 'all/' verified")

# Check: the sun/ for V2T
if not (embedding_path / "the sun/faiss.index").exists():
    fail("Missing faiss.index in the sun/")
if not (embedding_path / "the sun/meta.json").exists():
    fail("Missing meta.json in the sun/")
ok("Vectorstore 'the sun/' verified")

# 6. ENV check
env_vars = [k for k in os.environ if k.startswith("VOICE_")]
if not env_vars:
    fail("No VOICE_* environment variables found")
ok(f"ENV: {', '.join(env_vars)}")

# 7. /health
try:
    r = requests.get(f"{API}/health", timeout=2)
    if r.status_code != 200:
        fail(f"/health returned {r.status_code}")
except Exception as e:
    fail(f"API not reachable: {e}")
ok(f"/api/{BOT}/health → 200")

# 8. Persona switch (Voice)
try:
    from backend.core.persona import persona_manager
    p = persona_manager.activate("young")
    if p.name.lower() != "young":
        fail("Persona 'young' fallback triggered unexpectedly")
except Exception as e:
    fail(f"Persona switch failed: {e}")
ok("Persona switch (young) confirmed")

# 9. TTS-Test (V2V) – /tts/test liefert Länge
try:
    r = requests.get(f"{API}/tts/test", timeout=8)
    r.raise_for_status()
    data = r.json()
    if int(data.get("audio_length", 0)) < 2000:
        fail("TTS test: audio too small")
    ok(f"TTS test OK – audio_length={data.get('audio_length')}")
except Exception as e:
    fail(f"TTS test failed: {e}")

# 9b. The Sun (V2T) Test – Preview-Endpoint
try:
    r = requests.get(f"{API}/sun/preview", params={"question":"Short test"}, timeout=5)
    r.raise_for_status()
    data = r.json()
    for fld in ("headline","subheadline","body"):
        if fld not in data:
            fail(f"Sun preview missing: {fld}")
    ok("Sun preview JSON schema valid")
except Exception as e:
    fail(f"Sun preview failed: {e}")

# 10. WS
try:
    ws = websocket.create_connection(f"ws://localhost:{PORT}/api/{BOT}/ws/dialog", timeout=3)
    ws.send("handshake")
    msg = ws.recv()
    if "ws:ok" not in msg:
        fail("WS handshake failed")
    ws.close()
except Exception as e:
    fail(f"WebSocket error: {e}")
ok("WS dialog active")

# 11. Logging
session_dir = DATAROOT / "sessions" / BOT
if not session_dir.exists() or not any(session_dir.glob("*.jsonl")):
    fail("No session logs found")
ok("Logging: active")

print("✅ VERIFY PASSED – Bot deployment meets composite V2V + V2T requirements.")
