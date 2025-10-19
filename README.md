# Crownland AI — The Voice Platform

## Overview
CrownlandAI_new bundles the production stack for **The Voice**, a persona-driven conversational system. The repository contains:
- a FastAPI service (`backend/`) responsible for dialogue handling, persona management, retrieval, response generation, ASR, and TTS,
- a Django project (`server/crownland_site/`) that serves authenticated web pages and static assets,
- static front-end bundles (`server/crownland_site/chat/static`) plus the archived single-page legacy client under `legacy/frontend/thevoice/`,
- bot assets (`bots/thevoice/`) and vector stores (`data/vectorstore/`) that supply prompts, embeddings, and fallback audio,
- operational scripts (`scripts/`, `tests/`) for preflight checks, telemetry, and regression runs.

`root_asgi.py` glues Django and FastAPI together so one ASGI server can expose both the authenticated UI and the conversational APIs. In production the stack runs behind `systemd` (templated unit `crownland@thevoice.service`) with an Nginx reverse proxy terminating TLS and forwarding HTTP/WebSocket traffic to Gunicorn/Uvicorn on `127.0.0.1:8002`. Each service start executes `scripts/preflight.sh thevoice`, which enforces the SSOT (prompts, hashes, FAISS index, fallbacks, `.status` gate) before the worker boots.

## Architecture at a Glance
```
Browser (home.html + home.js)
      │
      ├─ HTTP GET /            → Django view `chat.views.home` (login required)
      │     └─ loads static UI + JS from /static
      │
      ├─ POST /api/thevoice/persona      (session persona & voice selection)
      ├─ POST /api/thevoice/asr          (audio → text via Whisper/ASR stub)
      ├─ GET  /api/thevoice/sun/preview  (Sun article preview)
      └─ WS   /api/thevoice/ws/dialog    (bidirectional conversation stream)
                 │
                 └→ FastAPI router (`backend/api/thevoice/*`)
                       │
                       └→ Core services (`backend/core/*`)
                             • persona_manager / state
                             • embeddings + FAISS vectorstore
                             • response generation & refusal logic
                             • ElevenLabs TTS + fallbacks
                             • session logging (`scripts/log_session.py`)
```
The `root_asgi.PathPrefixer` wrapper keeps FastAPI routes working under the mounted prefix `/api/thevoice`, while Django continues to serve everything else (including admin/auth and the chat template).

### Runtime Modules (V-Series Guarantees)
- **V1 – ElevenLabs Streaming TTS** (`backend/core/tts.py`, `backend/api/thevoice/ws_dialog.py`): persona voice IDs from `config/.env` or `bots/thevoice/voice_map.yaml` drive streamed audio responses; successful calls emit `audio_stream_start`/`audio_stream_end` frames.
- **V2 – Fallback Audio & Preload Greeting** (`backend/core/fallback.py`, `backend/api/thevoice/ws_preload.py`, `data/fallbacks/`, `data/preloads/thevoice/`): if TTS fails, persona-specific MP3s are returned; a preload clip plays once per session when the client opens the preload socket.
- **V4 – Session Logging** (`scripts/log_session.py`, `backend/core/memory.py`): every turn writes JSONL records under `data/sessions/thevoice/<date>/`, capturing persona, guard info, fallbacks, and response metadata.
- **V5 – Anti-Probe & Embedding Guard** (`backend/core/ethics.py`, `backend/core/response.py`, `backend/api/thevoice/ws_dialog.py`): prompts flow through `embedding_guard` and anti-probe detectors (Austrix rules + regex) before response generation; probe detections trigger persona-specific refusals or Sun articles.
- **V6 – Composite `io_mode`** (`backend/core/persona_manager.py`, `bots/thevoice/prompts/thevoice_1.0_botprofile.yaml`): Altman/Anand/Young run V2V (voice in/out), while The Sun runs V2T (voice in, structured text out). The UI and routers enforce persona-specific behaviour so users never see both audio and text simultaneously.

### Core Backend Services (where to start in the code)
- **Session & persona state** – `backend/core/persona_manager.py` persists persona choices per session and resolves voice IDs from `bots/thevoice/voice_map.yaml`.
- **Input guards & ethics** – `backend/core/ethics.py` performs embedding guards, anti-probe detection (including PLIM-managed Austrix rules), and routes refusals in `backend/core/refusals.py`.
- **Retrieval** – `backend/core/embeddings.py` decides when to retrieve context, loads FAISS indices via `backend/core/vectorstore/faiss_store.py`, and respects persona routing defined in `bots/thevoice/prompts/thevoice_2.0_embedding_plan.yaml`.
- **Response generation** – `backend/core/response.py` assembles prompts using system overlays, persona instructions, and RAG context, then calls OpenAI ChatCompletions (or deterministic fallbacks).
- **Audio generation** – `backend/core/tts.py` streams ElevenLabs audio with persona-aware voice settings and falls back to `backend/core/fallback.py`.
- **Transport** – `backend/api/thevoice/ws_dialog.py` handles interactive conversations; `answer.py` and `ws_stream.py` keep legacy REST/stream flows alive; `asr.py` bridges speech-to-text; `persona_handler.py` records persona selections; `ws_preload.py` delivers intro clips.

## Repository Layout
- `backend/` – FastAPI entry point (`main.py`) and core services under `backend/core/`.
  - `backend/api/thevoice/` – REST + WebSocket routers (`ws_dialog.py`, `asr.py`, `answer.py`, `persona_handler.py`, etc.).
  - `backend/core/` – persona manager, response generation, retrieval/embeddings, TTS, ethics guards, state helpers.
- `server/crownland_site/` – Django project. `chat/views.py` renders the chat UI, `chat/static/chat/home.js` drives the browser-side client.
- `legacy/frontend/thevoice/` – archival static single-page variant still exposed at `/app/thevoice` when present.
- `bots/thevoice/` – prompts, persona profiles, voice maps, embedding index, system hashes.
- `data/` – runtime assets:
  - `data/vectorstore/thevoice/` FAISS indices and metadata (`all/faiss.index`, `meta.json`).
  - `data/fallbacks/` persona-specific offline audio.
  - `data/preloads/thevoice/` optional preload clips for the welcome screen.
  - `data/sessions/thevoice/` JSONL session logs written by `scripts/log_session.py`.
- `scripts/` – operational tooling (e.g. `preflight.sh`, `log_session.py`, `fix_meta_json_format.py`).
- `tests/` – smoke tests and tooling for WebSocket handshakes, persona endpoints, TTS playback, etc.
- `docs/` – architecture briefs and runbooks referenced by the CAB compliance workflow.
- `config/.env` – environment configuration (contains secrets; **never commit actual keys**).

### System Single Source of Truth (SSOT)
- `bots/thevoice/prompts/thevoice_1.0_systemprompt.md` – locked system message (hash verified).
- `bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml` & `thevoice_1.0_botprofile.yaml` – persona definitions, `io_mode` mapping, voice policy.
- `bots/thevoice/prompts/embedding_index.yaml` – lists embedding archives/paths (no ZIPs currently); `hashes.yaml` stores SHA256 values for tamper detection.
- `bots/thevoice/voice_map.yaml` – SSOT for persona voice IDs used by TTS.
- `data/vectorstore/thevoice/all/{faiss.index, meta.json}` – FAISS store backing retrieval.
- **PLIM-enabled prompt files** – Many YAML/Markdown control files begin with a `# PLIM-GUIDE` block that instructs GPT tooling how to edit them safely (Prompt-Linked Infrastructure Modularity). Examples include `bots/thevoice/prompts/thevoice_2.0_system_overlays.yaml`, `thevoice_2.0_embedding_plan.yaml`, and `thevoice_2.0_anti_austrix_rules.yaml`. The concept brief lives at `data/embeddings/thevoice/PLIM - Prompt-Linked Infrastructure Modularity EN.md`.

## How The Voice Reaches the Django Front-End
1. **Authenticated entry point** – Users sign in via Django (`/accounts/login`). The `chat.home` view (`server/crownland_site/chat/views.py`) renders `home.html` with the user’s name.
2. **Static assets** – `home.html` loads compiled CSS/JS from `server/crownland_site/chat/static/chat/`. The JS bundle (`home.js`) defines the client runtime.
3. **Session handshake** – On load, `home.js` opens `ws://<host>/api/thevoice/ws/dialog`. `ws_dialog.py` accepts the socket, generates a server-side session ID (`sid`), and responds with `{"type":"ready","sid":...}`.
4. **Persona selection** – The browser POSTs to `/api/thevoice/persona` with header `X-Session-ID: <sid>`. `persona_handler.py` resolves the persona (voice vs. text mode) and caches it in `backend.core.state`.
5. **User input** – Typed input is sent directly over the WebSocket. Voice input is recorded in the browser, sent to `/api/thevoice/asr`, transcribed (prod uses Whisper via `asr_prod.py`), and the text result is sent over the socket.
6. **Backend pipeline** – `ws_dialog.py` guards the text (`embedding_guard`), checks for probes/refusals, retrieves grounding via `backend/core/embeddings.py`, and calls `generate_response()` to orchestrate LLM output or deterministic fallbacks.
7. **Outputs**:
   - Voice personas get streaming audio: ElevenLabs streaming chunks flow through `tts.py → generate_tts_audio_for_persona()`. The WebSocket emits `audio_stream_start`/`audio_stream_end` markers followed by binary audio buffers. The browser plays them, shows live visualizers, and logs telemetry.
   - The Sun persona stays text-only. `generate_sun_article()` returns structured headline/subheadline/body JSON which the UI renders.
8. **Telemetry** – `scripts/log_session.py` appends every prompt/response/event to per-session JSONL files. Django user IDs are bridged via cookies (`backend/core/auth_django.py`) so sessions can be tied to authenticated accounts.
9. **Fail-safes** – TTS failures fall back to persona MP3s (`backend/core/fallback.py`), probe detections return structured refusals or Sun articles (`backend/core/refusals.py`), and missing RAG context reverts to persona-only copy so the bot never emits raw model defaults.

The same FastAPI app conditionally mounts `/app/thevoice` from `legacy/frontend/thevoice` to keep the legacy static UI available; REST fallbacks such as `/api/thevoice/answer` remain for non-WebSocket clients.

## Environment & Configuration
Key environment variables live in `config/.env`. Do **not** ship real credentials; use placeholders for development.
- **Core**: `APP_PORT`, `PORT`, `ALLOWED_HOSTS`, `DEBUG`, `DJANGO_SECRET_KEY`.
- **Providers**: `OPENAI_API_KEY`, `OPENAI_MODEL`, `ELEVENLABS_API_KEY`, `ELEVEN_MODEL`, persona-specific `ELEVEN_VOICE_*`.
- **Behaviour flags**: `TEXT_ONLY`, `TTS_ENABLED`, `PERSONA_SELECTION_REQUIRED`, `PERSONA_TAG_HEADER`, `EMBEDDINGS_USE_OPENAI`.
- **Paths**: `EMBEDDINGS_DIR`, `EMBEDDINGS_INDEX`, `DJANGO_STATIC_ROOT`, `CAB_PATH`, etc.

For local development clone `config/.env` to a `.env.local` (or similar), replace secrets with your own, and ensure the file is excluded from version control.

The `scripts/preflight.sh` gate re-applies these SSOT paths from env, verifies hashes, checks `.status == ready`, ensures port 8002 is free, and validates FAISS/index assets before the worker starts; any deviation aborts startup with `[FAIL]`.

## Setup & Local Running
1. **Python environment**
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```
2. **Database**
   ```bash
   python server/crownland_site/manage.py migrate
   python server/crownland_site/manage.py createsuperuser
   ```
3. **Static assets**
   ```bash
   python server/crownland_site/manage.py collectstatic
   ```
4. **Bot assets** – Run `scripts/preflight.sh thevoice` to verify prompts, hashes, voice map, and FAISS indices.
5. **Start the stack**
   ```bash
   uvicorn root_asgi:app --host 127.0.0.1 --port 8002 --reload
   ```
   - Django routes (e.g. `/`, `/admin/`) remain available.
   - FastAPI endpoints are reachable at `/api/thevoice/*`.
6. **Log in and test**
   - Visit `http://127.0.0.1:8002/accounts/login/`, sign in with the superuser (or another account).
   - Navigate to `/` to load the chat UI, pick a persona, and interact.

### Voice & ASR
- ElevenLabs streaming requires `ELEVENLABS_API_KEY` and persona voice IDs. Without them, the system falls back to pre-recorded audio in `data/fallbacks`.
- ASR defaults to Whisper via `backend/api/thevoice/asr_prod.py` (requires `faster-whisper` dependencies). If unavailable, the stub in `backend/core/asr_stub.py` is used.

### Retrieval-Augmented Generation
- FAISS indices live under `data/vectorstore/thevoice/all/`. `backend/core/embeddings.py` decides whether to retrieve context (`should_use_rag`) and filters noisy chunks before handing them to the LLM.
- Embedding model selection is controlled via `OPENAI_EMBED_MODEL`; if unset, a deterministic hash-based fallback keeps behaviour consistent.
- 2025-10 update: persona routing (`bots/thevoice/prompts/thevoice_2.0_embedding_plan.yaml`) now uses the actual FAISS `category` labels (`core`, `qa`, `architecture`, `collaboration`, etc.). Retrieval immediately picks up the new priorities; re-run the embedding build only if you need deterministic diffing.

## Observability & Telemetry
- **Session logs** – JSONL files in `data/sessions/thevoice/YYYY-MM-DD/` capture every prompt/response/event. `scripts/log_session.py` also supports discovery helpers for tooling.
- **Diagnostics** – `GET /api/thevoice/diag/rag` surfaces retrieval decisions, `/api/thevoice/sun/preview` renders Sun articles without WebSocket context.
- **Server logs** – Standard logging outputs to stdout; TTS, ASR, and refusal events log to dedicated channels (`crownland.tts`, `crownland.asr`, etc.).

## Operations Runbook (Production)
- **Service control**:
  ```bash
  sudo systemctl restart crownland@thevoice.service   # restarts Gunicorn after preflight
  sudo journalctl -u crownland@thevoice.service -f    # follow preflight + runtime logs
  ```
  The unit loads `config/.env`, runs `scripts/preflight.sh thevoice`, then launches Gunicorn (`backend/main:app`) with a single Uvicorn worker to preserve per-process persona state.
- **Cold start after code/prompt changes**:
  1. (Optional) purge bytecode: `sudo find . -name '__pycache__' -type d -exec rm -rf {} +`.
  2. `sudo systemctl daemon-reload` and `sudo systemctl reset-failed crownland@thevoice.service`.
  3. `sudo systemctl start crownland@thevoice.service` and monitor logs (`journalctl -u ... -f`).
- **Manual preflight**: `bash -x scripts/preflight.sh thevoice` – must report `[PRE] ✅ All preflight checks passed`.
- **Smoke tests**:
  - REST audio: `curl -sS -X POST http://127.0.0.1:8002/api/thevoice/answer -H 'Content-Type: application/json' -d '{"prompt":"Hello"}' --output /tmp/out.mp3`.
  - Persona ACK: `curl -sS -X POST http://127.0.0.1:8002/api/thevoice/persona -H 'Content-Type: application/json' -H "X-Session-ID: <uuid>" -d '{"persona":"young"}'`.
  - WebSocket handshake: ensure `101 Switching Protocols` on `/api/thevoice/ws/{dialog|preload|stream}`.
  - Embedding state: `curl http://127.0.0.1:8002/api/thevoice/state` → `{"embeddings":{"bound":true,...}}`.
- **Common fixes**:
  - Hash mismatch → recompute `bots/thevoice/prompts/hashes.yaml` with fresh SHA256 values for system prompt, persona profile, voice map, embedding index.
  - Missing FAISS files → rebuild via `python3 scripts/build_faiss_thevoice.py`.
  - Port stuck → preflight kills stale PIDs automatically (`lsof -ti TCP:8002`), but verify only Gunicorn processes remain.

## Testing & Tools
- WebSocket smoke tests (`tests/ws_*.py`) exercise persona selection, handshake, and streaming audio.
- API unit tests (`tests/test_answer.py`, `tests/test_rag_pipeline.py`) validate core behaviours.
- Batch tools in `data/test_runs/` capture historical evaluation runs.
- `scripts/fix_meta_json_format.py` and related helpers maintain FAISS metadata consistency.
- `scripts/verify_bot.py` (run manually) complements `scripts/preflight.sh` by asserting CAB module readiness in staging.

## Operational Notes
- **Service unit files** under `bots/thevoice/` (`*.service`) document systemd deployment configuration.
- **CAB compliance documents** in `CAB/` and `docs/` define behavioural rules (referenced by `backend/core/prompt_assembly.py` and ethics logic).
- **Static hosting** – Collected assets go to `static_root/` when `DJANGO_STATIC_ROOT` is set; the ASGI server serves them at `/static`.
- **Legacy endpoints** – `/api/thevoice/answer` streams audio for older clients; `/api/thevoice/replay` is intentionally deprecated.

## Next Steps
- Configure your own `.env` with valid provider keys.
- Keep the vector store, prompt hashes, and voice map in sync with `scripts/preflight.sh`.
- Add monitoring around session logs and WebSocket disconnects before production rollouts.
- To enable the Polaris client, grant users the *Polaris Access* Django group; authorised accounts see the Polaris overlay and hit the `/api/polaris/*` FastAPI surfaces. Create the group once in Django Admin (`/admin/auth/group/`) or via `python manage.py shell` if it does not yet exist, or adjust `POLARIS_ACCESS_GROUP` in `server/crownland_site/chat/views.py`.
