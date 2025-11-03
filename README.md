# Crownland AI — The Voice Platform

## Overview
CrownlandAI_new bundles the production stack for **The Voice** (multi-persona) and **Polaris** (single-persona crisis analyst). The repository contains:
- a FastAPI service (`backend/`) responsible for dialogue handling, persona management, retrieval, response generation, ASR, and TTS,
- a Django project (`server/crownland_site/`) that serves authenticated web pages and static assets,
- static front-end bundles (`server/crownland_site/chat/static`) plus the archived single-page legacy client under `legacy/frontend/thevoice/`,
- bot assets (`bots/<bot>/`) and vector stores (`data/vectorstore/<bot>/`) that supply prompts, embeddings, and fallback audio (Polaris ships under `bots/Polaris 1.0/` with its own SSOT),
- operational scripts (`scripts/`, `tests/`) for preflight checks, telemetry, and regression runs.

`root_asgi.py` glues Django and FastAPI together so one ASGI server can expose both the authenticated UI and the conversational APIs. In production the stack runs behind `systemd` (templated units such as `crownland@thevoice.service` and `crownland@polaris.service`) with an Nginx reverse proxy terminating TLS and forwarding HTTP/WebSocket traffic to Gunicorn/Uvicorn on `127.0.0.1:8002`. Before any worker starts, `scripts/ops/preflight.sh <bot>` validates the bot’s SSOT (hashes, FAISS index, fallbacks, `.status` gate) and builds a vectorstore on demand if it is missing.

## Architecture at a Glance
```
Browser (home.html + home.js)
      │
      ├─ HTTP GET /            → Django view `chat.views.home` (login required)
      │     └─ loads static UI + JS from /static
      │
      ├─ POST /api/thevoice/persona      (session persona & voice selection)
      ├─ GET  /api/thevoice/sun/preview  (Sun article preview)
      ├─ WS   /api/thevoice/ws/dialog    (bidirectional conversation stream incl. audio uploads)
      └─ WS   /api/polaris/ws/dialog     (single-persona crisis analyst stream)
                 │
                 ├→ FastAPI router (`backend/api/thevoice/*`)
                 └→ FastAPI router (`backend/api/polaris/*`)
                       │
                       └→ Core services (`backend/core/*`)
                             • persona_manager / state
                             • embeddings + FAISS vectorstore
                             • response generation & refusal logic
                             • ElevenLabs TTS + fallbacks
                             • session logging (`scripts/ops/log_session.py`)
```
The `root_asgi.PathPrefixer` wrapper keeps FastAPI routes working under the mounted prefix `/api/thevoice`, while Django continues to serve everything else (including admin/auth and the chat template).

### Runtime Modules (V-Series Guarantees)
- **V1 – ElevenLabs Streaming TTS** (`backend/core/tts.py`, `backend/api/thevoice/ws_dialog.py`): persona voice IDs from `config/.env` or `bots/thevoice/voice_map.yaml` drive streamed audio responses; successful calls emit `audio_stream_start`/`audio_stream_end` frames.
- **V2 – Fallback Audio & Preload Greeting** (`backend/core/fallback.py`, `backend/api/thevoice/ws_preload.py`, `data/fallbacks/`, `data/preloads/thevoice/`): if TTS fails, persona-specific MP3s are returned; a preload clip plays once per session when the client opens the preload socket.
- **V4 – Session Logging** (`scripts/ops/log_session.py`, `backend/core/memory.py`): every turn writes JSONL records under `data/sessions/thevoice/<date>/`, capturing persona, guard info, fallbacks, and response metadata.
- **V5 – Anti-Probe & Embedding Guard** (`backend/core/ethics.py`, `backend/core/response.py`, `backend/api/thevoice/ws_dialog.py`): prompts flow through `embedding_guard` and anti-probe detectors (Austrix rules + regex) before response generation; probe detections trigger persona-specific refusals or Sun articles.
- **V6 – Composite `io_mode`** (`backend/core/persona_manager.py`, `bots/thevoice/prompts/thevoice_1.0_botprofile.yaml`): Altman/Anand/Young run V2V (voice in/out), while The Sun runs V2T (voice in, structured text out). The UI and routers enforce persona-specific behaviour so users never see both audio and text simultaneously.
- **V7 – Polaris Crisis Analyst** (`backend/api/polaris/*`): single-persona voice service that reuses the shared guardrails, retrieval, and logging stack but skips persona selection. Polaris routes every turn through the same RAG pipeline against `bots/Polaris 1.0/Polaris System Files/`.

### Core Backend Services (where to start in the code)
- **Session & persona state** – `backend/core/persona_manager.py` persists persona choices per session and resolves voice IDs from each bot’s `voice_map.yaml` (The Voice, Polaris, etc.).
- **Input guards & ethics** – `backend/core/ethics.py` performs embedding guards, anti-probe detection (including PLIM-managed Austrix rules), and routes refusals in `backend/core/refusals.py`.
- **Retrieval** – `backend/core/embeddings.py` decides when to retrieve context, loads FAISS indices via `backend/core/vectorstore/faiss_store.py`, and respects persona routing defined in each bot’s embedding plan (e.g. `bots/thevoice/prompts/thevoice_2.0_embedding_plan.yaml`, `bots/Polaris 1.0/Polaris System Files/polaris_1.0_embedding_plan_EN.yaml`). Markdown chunking now defaults to ~1,200 tokens with a 150-token overlap (`backend/core/chunking/md_chunker.py`); tweak `CHUNK_MAX_TOKENS` / `CHUNK_OVERLAP_TOKENS` in `config/.env` if a persona needs different granularity.
- **Response generation** – `backend/core/response.py` assembles prompts using system overlays, persona instructions, and RAG context, then calls OpenAI ChatCompletions (or deterministic fallbacks).
- **Audio generation** – `backend/core/tts.py` streams ElevenLabs audio with persona-aware voice settings and falls back to `backend/core/fallback.py`.
- **Transport** – `backend/api/thevoice/ws_dialog.py` handles interactive conversations; `answer.py` and `ws_stream.py` keep legacy REST/stream flows alive; `asr.py` bridges speech-to-text; `persona_handler.py` records persona selections; `ws_preload.py` delivers intro clips.

## Repository Layout
- `backend/` – FastAPI entry point (`main.py`) and core services under `backend/core/`.
  - `backend/api/thevoice/` – REST + WebSocket routers (`ws_dialog.py`, `asr.py`, `answer.py`, `persona_handler.py`, etc.).
  - `backend/core/` – persona manager, response generation, retrieval/embeddings, TTS, ethics guards, state helpers.
- `server/crownland_site/` – Django project. `chat/views.py` renders the chat UI, `chat/static/chat/home.js` drives the browser-side client.
- `legacy/frontend/thevoice/` – archival static single-page variant still exposed at `/app/thevoice` when present.
- `bots/<bot>/` – prompts, persona profiles, voice maps, embedding index, system hashes (e.g. `bots/thevoice/`, `bots/Polaris 1.0/`).
- `server/crownland_site/chat/static/chat/polaris.js` – lightweight frontend runtime for the Polaris overlay (audio capture/streaming mirroring `home.js`).
- `data/` – runtime assets:
  - `data/vectorstore/<bot>/` FAISS indices and metadata (`all/faiss.index`, `meta.json`); new bots such as Polaris can auto-materialise this directory on first retrieval if it is missing.
  - `data/fallbacks/` persona-specific offline audio.
  - `data/preloads/thevoice/` optional preload clips for the welcome screen.
  - `data/sessions/thevoice/` JSONL session logs written by `scripts/ops/log_session.py`.
- `scripts/` – structured tooling: `scripts/ops/` holds deployment & asset maintenance helpers (`preflight.sh`, `log_session.py`, `build_faiss_*`, ElevenLabs generators, AZM), while `scripts/dev/` bundles local debugging aids (`analyse_full.py`, `debug_routes.py`, `verify_all.py`).
- `tests/` – smoke tests and tooling for WebSocket handshakes, persona endpoints, TTS playback, etc.
- `docs/` – architecture briefs and runbooks referenced by the CAB compliance workflow.
- `config/.env` – environment configuration (contains secrets; **never commit actual keys**).

### System Single Source of Truth (SSOT)
- `bots/thevoice/prompts/thevoice_1.0_systemprompt.md` – locked system message (hash verified).
- `bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml` & `thevoice_1.0_botprofile.yaml` – persona definitions, `io_mode` mapping, voice policy.
- `bots/thevoice/prompts/embedding_index.yaml` – lists embedding archives/paths (no ZIPs currently); `hashes.yaml` stores SHA256 values for tamper detection. Polaris mirrors the same structure under `bots/Polaris 1.0/Polaris System Files/` (with `polaris_1.0_hashes.yaml` and its own `.status`).
- `bots/<bot>/voice_map.yaml` – SSOT for persona voice IDs used by TTS (single voice in Polaris, per-persona mapping in The Voice).
- `data/vectorstore/<bot>/all/{faiss.index, meta.json}` – FAISS store backing retrieval per bot. Missing stores are rebuilt automatically during preflight via `embeddings.ensure_store`.
- **PLIM-enabled prompt files** – Many YAML/Markdown control files begin with a `# PLIM-GUIDE` block that instructs GPT tooling how to edit them safely (Prompt-Linked Infrastructure Modularity). Examples include `bots/thevoice/prompts/thevoice_2.0_system_overlays.yaml`, `thevoice_2.0_embedding_plan.yaml`, and `thevoice_2.0_anti_austrix_rules.yaml`. The concept brief lives at `data/embeddings/thevoice/PLIM - Prompt-Linked Infrastructure Modularity EN.md`.

## How The Voice Reaches the Django Front-End
1. **Authenticated entry point** – Users sign in via Django (`/accounts/login`). The `chat.home` view (`server/crownland_site/chat/views.py`) renders `home.html` with the user’s name.
2. **Static assets** – `home.html` loads compiled CSS/JS from `server/crownland_site/chat/static/chat/`. The JS bundle (`home.js`) defines the client runtime.
3. **Session handshake** – On load, `home.js` opens `ws://<host>/api/thevoice/ws/dialog`. `ws_dialog.py` accepts the socket, generates a server-side session ID (`sid`), and responds with `{"type":"ready","sid":...}`.
4. **Persona selection** – The browser POSTs to `/api/thevoice/persona` with header `X-Session-ID: <sid>`. `persona_handler.py` resolves the persona (voice vs. text mode) and caches it in `backend.core.state`.
5. **User input** – Typed input is sent directly over the WebSocket. Voice input is recorded in the browser, chunked, and uploaded over the dialog WebSocket (`audio_start` → binary frames → `audio_end`). The backend buffers the bytes and hands them to the unified ASR pipeline in `backend/core/asr/`: OpenAI Whisper is attempted first, a local faster-whisper CPU model is used as a fallback, and only then does the stub respond. The transcription returns structured latency/cost metadata that is logged and immediately fed back into the response pipeline (no separate HTTP hop). The legacy `POST /api/thevoice/asr` remains available for diagnostics and tooling.
6. **Backend pipeline** – `ws_dialog.py` guards the text (`embedding_guard`), checks for probes/refusals, retrieves grounding via `backend/core/embeddings.py`, and calls `generate_response()` to orchestrate LLM output or deterministic fallbacks.
7. **Outputs**:
   - Voice personas get realtime streaming audio: `backend/core/voice_stream.py` streams OpenAI deltas directly into ElevenLabs' realtime WebSocket, emitting `audio_stream_start`/`audio_stream_end` markers and binary audio frames on the WebSocket. If realtime fails, the service falls back to the legacy HTTP chunk stream or cached MP3 personas.
   - The Sun persona stays text-only. `generate_sun_article()` returns structured headline/subheadline/body JSON which the UI renders.
8. **Telemetry** – `scripts/ops/log_session.py` appends every prompt/response/event to per-session JSONL files and now enriches ASR entries with wall-clock latency, upstream latency, duration, and spend estimates. Django user IDs are bridged via cookies (`backend/core/auth_django.py`) so sessions can be tied to authenticated accounts. Prometheus metrics for ASR latency/cost are exposed under `/metrics` and require a bearer token defined via `PROMETHEUS_METRICS_TOKEN` (see `docs/operations/prometheus.md`).
9. **Fail-safes** – TTS failures fall back to persona MP3s (`backend/core/fallback.py`), probe detections return structured refusals or Sun articles (`backend/core/refusals.py`), and missing RAG context reverts to persona-only copy so the bot never emits raw model defaults.

The same FastAPI app conditionally mounts `/app/thevoice` from `legacy/frontend/thevoice` to keep the legacy static UI available; REST fallbacks such as `/api/thevoice/answer` remain for non-WebSocket clients.

## Environment & Configuration
Key environment variables live in `config/.env`. Do **not** ship real credentials; use placeholders for development.
- **Core**: `APP_PORT`, `PORT`, `ALLOWED_HOSTS`, `DEBUG`, `DJANGO_SECRET_KEY`.
- **Providers**: `OPENAI_API_KEY`, `OPENAI_MODEL` (Default: `gpt-4o`, keep in sync with `runbook/model_target.yaml` if you swap models), `ELEVENLABS_API_KEY`, `ELEVEN_MODEL`, persona-specific `ELEVEN_VOICE_*`.
- **Voice streaming**: `VOICE_REALTIME_STREAMING` (default `true`) enables the OpenAI→ElevenLabs realtime bridge. Set to `false` to fall back to legacy HTTP chunk streaming; set `ELEVEN_STREAMING=0` to disable streaming entirely.
- **ASR**: `ASR_BACKEND` (`openai` default) controls the active pipeline, `WHISPER_CHUNK_SECONDS` / `WHISPER_TIMEOUT_S` tune upstream chunking, `WHISPER_USD_PER_MINUTE` feeds cost projections, and `LOCAL_WHISPER_*` (`MODEL`, `DEVICE`, `COMPUTE_TYPE`, `LANGUAGE`, `BEAM_SIZE`, `BEST_OF`, `VAD`) configure the CPU fallback.
- **Behaviour flags**: `TEXT_ONLY`, `TTS_ENABLED`, `PERSONA_SELECTION_REQUIRED`, `PERSONA_TAG_HEADER`, `EMBEDDINGS_USE_OPENAI`.
- **Paths**: `EMBEDDINGS_DIR`, `EMBEDDINGS_INDEX`, `DJANGO_STATIC_ROOT`, `CAB_PATH`, etc.
- **Ports**: `PORT` (default 8002 for The Voice) and optional `PORT_<BOT>` overrides such as `PORT_POLARIS=8003` for separate workers.

Änderungen am genutzten LLM erfolgen ausschließlich über `OPENAI_MODEL`. Passe bei einem Modellwechsel sowohl diesen Env-Wert als auch `runbook/model_target.yaml` an, damit Preflight und Telemetrie konsistent bleiben (z. B. auf `gpt-5` oder künftige Releases).

For local development clone `config/.env` to a `.env.local` (or similar), replace secrets with your own, and ensure the file is excluded from version control.

The `scripts/ops/preflight.sh` gate re-applies these SSOT paths from env, verifies hashes, checks `.status == ready`, ensures port 8002 is free, and validates FAISS/index assets before the worker starts; any deviation aborts startup with `[FAIL]`.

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
4. **Bot assets** – Run `scripts/ops/preflight.sh thevoice` to verify prompts, hashes, voice map, and FAISS indices.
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
- ASR defaults to Whisper via `backend/core/asr/openai_whisper.py` behind the WebSocket pipeline. If the upstream call fails, `backend/core/asr/local_whisper.py` runs a local faster-whisper model on CPU before finally falling back to the deterministic stub in `backend/core/asr/stub.py`.

### Realtime Voice Streaming
- OpenAI tokens are piped directly into ElevenLabs via `VoiceStreamPipeline` (`backend/core/voice_stream.py`). The pipeline now consumes the official `AsyncStream[ChatCompletionChunk]` interface and emits audio as soon as the first text delta arrives.
- Text fragments are buffered by `_async_text_chunker` (`backend/core/tts.py`) and flushed aggressively (`ELEVEN_STREAM_CHUNK_CHARS`, default `60`, overridable via `.env`) so ElevenLabs can synthesise while the LLM is still producing the answer. Set `ELEVEN_STREAM_MIN_CHARS` (default `32`) to tune the earliest flush.
- ElevenLabs realtime chunking respects the provider's 50 ms minimum. Override `ELEVEN_CHUNK_SCHEDULE` (comma-separated milliseconds, default `80,160,240,320`) to tune cadence; any value below 50 ms is automatically clamped.
- The web client streams those chunks straight to the user via `MediaSource` (with an automatic fallback to buffered playback if unsupported), so speech now starts as soon as ElevenLabs begins emitting audio.
- Additional voice bots (e.g. Polaris) reuse the shared streaming handler (`backend/api/voice_stream_handler.py`) and frontend logic (`server/crownland_site/chat/static/chat/*.js`), making it easy to onboard further personas without duplicating TTS plumbing.
- To smoke-test the end-to-end stream locally, export `VOICE_REALTIME_STREAMING=true`, run `uvicorn backend.main:app`, and issue `curl -N -H "X-Text-Only: false" -H "Accept: audio/mpeg" --data '{"prompt":"Give me a quick status."}' http://127.0.0.1:8002/api/thevoice/answer --output /tmp/out.mp3`. You should hear audio within a few hundred milliseconds of the request rather than after the full completion finishes.

### Retrieval-Augmented Generation
- FAISS indices live under `data/vectorstore/<bot>/all/`. `backend/core/embeddings.py` decides whether to retrieve context (`should_use_rag`) and filters noisy chunks before handing them to the LLM. If a bot (e.g. Polaris) does not yet have a persisted FAISS store, the first retrieval call will autodiscover its sources under `/bots/<bot>/` and materialise `data/vectorstore/<bot>/all/{faiss.index,meta.json}` on the fly.
- Embedding model selection is controlled via `OPENAI_EMBED_MODEL`; if unset, a deterministic hash-based fallback keeps behaviour consistent.
- 2025-10 update: persona routing (`bots/thevoice/prompts/thevoice_2.0_embedding_plan.yaml`) now uses the actual FAISS `category` labels (`core`, `qa`, `architecture`, `collaboration`, etc.). Retrieval immediately picks up the new priorities; re-run the embedding build only if you need deterministic diffing.

### How The Voice Assembles Responses
- **Preflight & asset integrity** – `scripts/ops/preflight.sh thevoice` checks that `bots/thevoice/prompts/hashes.yaml` matches the committed prompt files, that `bots/thevoice/prompts/embedding_index.yaml` can be resolved into archives under `data/embeddings/thevoice/`, and that `data/vectorstore/thevoice/all/{faiss.index,meta.json}` is present before the worker starts. Any mismatch aborts the deployment.
- **Runtime instruction stack** – `backend/core/prompt_assembly.build_system_message()` loads the core system brief from `bots/thevoice/prompts/thevoice_1.0_systemprompt.md`, merges persona overlays taken from `bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml`, and appends CAB/Behaviour/Ethics guardrails before every LLM call; the system brief itself references the PLIM-controlled files (`thevoice_2.0_system_overlays.yaml`, `thevoice_2.0_response_style.yaml`, `thevoice_2.0_fallback_behavior.yaml`, `thevoice_2.0_anti_austrix_rules.yaml`) that constrain tone, fallbacks, and safety expectations.
- **Safety gate before retrieval** – Incoming text is normalised via `backend/core/ethics.embedding_guard()` and evaluated against anti-probe detectors sourced from `backend/core/chunking/anti_austrix_parser.py` or the built-in regex in `backend/api/thevoice/ws_dialog.py`. Matches trigger persona-aware refusals assembled in `backend/core/refusals.py`, or—in the Sun persona—an editorial refusal article.
- **Retrieval routing** – `backend/core/embeddings.select_chunks()` embeds the question, queries the FAISS store in `data/vectorstore/thevoice/all/`, and enforces persona/category priorities from `bots/thevoice/prompts/thevoice_2.0_embedding_plan.yaml` (primary/secondary/optional buckets; safety chunks withheld). If the FAISS store is missing, the module re-chunks the Markdown listed in `embedding_index.yaml` and rebuilds the index deterministically.
- **Preflight vectorstore hydration** – `scripts/ops/preflight.sh <bot>` calls `backend.core.embeddings.ensure_store()` so Polaris and The Voice always start with a consistent FAISS index, even if only raw Markdown embeddings are present.
- **Prompt construction & LLM call** – `backend/core/response.generate_response()` decides whether to use RAG (`should_use_rag`), stitches the retrieved context into the user message, and calls OpenAI Chat Completions with the system prompt described above. Output is sanitised via `backend/core/ethics.guard_output()` and optionally trimmed by `backend/core/concise.trim_text()` when voice conciseness flags are active.
- **Voice & fallback handling** – Persona resolution in `backend/core/persona_manager.py` maps each session to voice IDs defined in `bots/thevoice/voice_map.yaml`. Audio goes through `backend/core/tts.generate_tts_audio_for_persona()`; if synthesis fails the fallback policy in `bots/thevoice/prompts/thevoice_2.0_fallback_behavior.yaml` forces playback of the persona-specific MP3 under `data/fallbacks/thevoice/`.
- **Logging & observability** – Every turn is recorded through `scripts/ops/log_session.py` (user prompt, bot payload, TTS/fallback diagnostics), allowing post-hoc verification that RAG chunks, anti-Austrix events, and persona switches ran under the expected guardrails.
- **Polaris parity** – The Polaris endpoint (`/api/polaris/ws/dialog`) reuses the same guard, retrieval, and logging stack. Its assets live in `bots/Polaris 1.0/Polaris System Files/`, and `scripts/ops/preflight.sh polaris` validates hashes and materialises `data/vectorstore/polaris/` before the service boots.

### October 2025 Dialogue Updates
- Retrieval ranking now explicitly down-weights self-descriptive persona/identity chunks (`backend/core/embeddings.select_chunks`). Topic-specific material is preferred unless no other hit satisfies the query.
- The WebSocket orchestrator keeps a short rolling memory of the recent turns (`backend/api/thevoice/ws_dialog.py`). Follow-up prompts that rely on pronouns or “what were we talking about?” resolve from this buffer without re-querying RAG, preventing derailments caused by typos.
- Voice streaming supports precomputed textual replies (`backend/api/voice_stream_handler.py`) so reminder answers broadcast coherently across both text-only and voice personas.

### Polaris Overlay & Behaviour
- Access is gated by the *Polaris Access* Django group; authorised users see the Polaris panel in `home.html` and interact with `server/crownland_site/chat/static/chat/polaris.js`.
- No persona selection step: the backend locks the persona to `polaris` and streams audio using the voice specified in `polaris_voice_map.yaml`.
- Prompts, behavioural anchors, and judgement templates reside in `bots/Polaris 1.0/Polaris System Files/` (system prompt, persona profile, embedding plan, language/identity modules).
- Retrieval hits the Polaris FAISS index under `data/vectorstore/polaris/all/` with the same safety filters and anti-probe guardrails as The Voice.
- Front-end interactions (start/stop recording, transcript rendering) share the same telemetry and logging hooks as The Voice, keeping observability consistent across bots.

## Observability & Telemetry
- **Session logs** – JSONL files in `data/sessions/<bot>/YYYY-MM-DD/` capture every prompt/response/event. `scripts/ops/log_session.py` also supports discovery helpers for tooling.
- **Diagnostics** – `GET /api/thevoice/diag/rag` surfaces retrieval decisions, `/api/thevoice/sun/preview` renders Sun articles without WebSocket context.
- **Server logs** – Standard logging outputs to stdout; TTS, ASR, and refusal events log to dedicated channels (`crownland.tts`, `crownland.asr`, etc.).
- **Prometheus** – `/metrics` is guarded by a bearer token. Set `PROMETHEUS_METRICS_TOKEN`, point your Prometheus scrape job to the endpoint using a bearer token or token file, and review the deployment notes in `docs/operations/prometheus.md`. For local testing, toggle `PROMETHEUS_METRICS_ALLOW_UNAUTH=true`.

## Operations Runbook (Production)
- **Service control**:
  ```bash
  sudo systemctl restart crownland@thevoice.service    # The Voice
  sudo systemctl restart crownland@polaris.service     # Polaris (if deployed)
  sudo journalctl -u crownland@thevoice.service -f     # follow preflight + runtime logs
  sudo journalctl -u crownland@polaris.service  -f
  ```
  Each unit loads `config/.env`, runs `scripts/ops/preflight.sh <bot>`, then launches Gunicorn (`backend/main:app`) with a single Uvicorn worker to preserve per-process persona state.
- **Cold start after code/prompt changes**:
  1. (Optional) purge bytecode: `sudo find . -name '__pycache__' -type d -exec rm -rf {} +`.
  2. `sudo systemctl daemon-reload` and `sudo systemctl reset-failed crownland@thevoice.service` (repeat for `crownland@polaris.service` if needed).
  3. `sudo systemctl start crownland@thevoice.service` (and/or `@polaris`) and monitor logs (`journalctl -u ... -f`).
- **Manual preflight**: `bash -x scripts/ops/preflight.sh <bot>` – must report `[PRE] ✅ All preflight checks passed` for `thevoice` and `polaris` individually.
- **Smoke tests**:
  - The Voice REST audio: `curl -sS -X POST http://127.0.0.1:8002/api/thevoice/answer -H 'Content-Type: application/json' -d '{"prompt":"Hello"}' --output /tmp/out.mp3`.
  - Polaris dialog: `wscat -c ws://127.0.0.1:8002/api/polaris/ws/dialog` (send a prompt, expect judgment-first response + audio frames).
  - Persona ACK (The Voice): `curl -sS -X POST http://127.0.0.1:8002/api/thevoice/persona -H 'Content-Type: application/json' -H "X-Session-ID: <uuid>" -d '{"persona":"young"}'`.
  - WebSocket handshake: ensure `101 Switching Protocols` on `/api/thevoice/ws/{dialog|preload|stream}` and `/api/polaris/ws/dialog`.
  - Embedding state: `curl http://127.0.0.1:8002/api/thevoice/state` → `{"embeddings":{"bound":true,...}}` (Polaris surfaces status via service logs).
- **Common fixes**:
  - Hash mismatch → recompute the relevant `bots/<bot>/..._hashes.yaml` with fresh SHA256 values for system prompt, persona profile, voice map, embedding index.
  - Missing FAISS files → run `scripts/ops/preflight.sh <bot>` (auto-build) or rebuild via `python3 scripts/ops/build_faiss_thevoice.py` for The Voice.
  - Port stuck → preflight kills stale PIDs automatically (`lsof -ti TCP:8002`), but verify only Gunicorn processes remain.
  - Separate ports → if you run multiple `crownland@<bot>.service` instances, set `PORT_<BOT>` in `config/.env` (e.g. `PORT_POLARIS=8003`) and create a systemd drop-in `sudo tee /etc/systemd/system/crownland@polaris.service.d/override.conf <<'EOF'\n[Service]\nEnvironment=PORT=8003\nEOF` followed by `sudo systemctl daemon-reload`.

## Testing & Tools
- WebSocket smoke tests (`tests/manual/ws_*.py`) exercise persona selection, handshake, and streaming audio.
- Automated pytest suites live in `tests/auto/` (e.g. `tests/auto/test_metrics_endpoint.py`, `tests/auto/test_rag_pipeline.py`) to validate core behaviours.
- Batch tools in `data/test_runs/` capture historical evaluation runs.
- `scripts/fix_meta_json_format.py` and related helpers maintain FAISS metadata consistency.
- `legacy/scripts/verify_bot.py` (run manually) complements `scripts/ops/preflight.sh` by asserting CAB module readiness in staging.

## Operational Notes
- **Service unit files** under `bots/thevoice/` (`*.service`) document systemd deployment configuration.
- **Governance artefacts** in `docs/governance/` (CAB, Behaviour, Ethics) are consumed by `backend/core/prompt_assembly.py` and the ethics layer to enforce contract compliance.
- **Static hosting** – Collected assets go to `static_root/` when `DJANGO_STATIC_ROOT` is set; the ASGI server serves them at `/static`.
- **Legacy endpoints** – `/api/thevoice/answer` streams audio for older clients; `/api/thevoice/replay` is intentionally deprecated.
- **WebSocket audio limits** – `WS_AUDIO_MAX_BYTES` (default ~23 MB) and `WS_AUDIO_MIN_BYTES` (default 2 KB) guard microphone uploads; adjust them in the environment if browsers produce larger blobs.

## Documentation Map
- Governance policies live under `docs/governance/` (`CAB_1.2_EN.txt`, `Crownbot-Behaviour_1.2_EN.txt`, `crownland-ethics-core_EN.txt`) and are referenced by the prompt assembly and refusal logic.
- Operational runbooks sit in `docs/operations/` (recurring command catalog, The Voice QA flow, full voice rollout procedure); treat the `.odt` as the canonical printable briefing.
- Quality assurance material starts in `docs/qa/` (`voice_mode.md`) and should be expanded with new regression scenarios as they are automated.

## Next Steps
- Configure your own `.env` with valid provider keys.
- Keep the vector store, prompt hashes, and voice map in sync with `scripts/ops/preflight.sh`.
- Add monitoring around session logs and WebSocket disconnects before production rollouts.
- To enable the Polaris client, grant users the *Polaris Access* Django group; authorised accounts see the Polaris overlay and hit the `/api/polaris/*` FastAPI surfaces. Create the group once in Django Admin (`/admin/auth/group/`) or via `python manage.py shell` if it does not yet exist, or adjust `POLARIS_ACCESS_GROUP` in `server/crownland_site/chat/views.py`.
