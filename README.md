# Crownland AI — The Voice Platform

## Overview
CrownlandAI_new bundles the production stack for **The Voice** (multi-persona) and **Polaris** (single-persona crisis analyst). The repository contains:
- a FastAPI service (`backend/`) responsible for dialogue handling, persona management, retrieval, response generation, ASR, and TTS,
- a Django project (`server/crownland_site/`) that serves authenticated web pages and static assets,
- static front-end bundles (`server/crownland_site/chat/static`) plus the archived single-page legacy client under `archive/legacy/frontend/thevoice/` (disabled by default; enable with `ENABLE_LEGACY_UI=1` if the legacy app must be mounted),
- bot assets (`bots/<bot>/`) and vector stores (`data/vectorstore/<bot>/`) that supply prompts, embeddings, and fallback audio (Polaris ships under `bots/Polaris 1.0/` with its own SSOT),
- operational scripts (`scripts/`, `tests/`) for preflight checks, telemetry, and regression runs.

`apps/gateway/asgi.py` glues Django and FastAPI together so one ASGI server can expose both the authenticated UI and the conversational APIs. The paired FastAPI app now lives in `apps/gateway/fastapi.py`, making the deployment entry points explicit and easier to test. In production the stack runs behind `systemd` (templated units such as `crownland@thevoice.service` and `crownland@polaris.service`) with an Nginx reverse proxy terminating TLS and forwarding HTTP/WebSocket traffic to Gunicorn/Uvicorn on `127.0.0.1:8002`. Before any worker starts, `scripts/ops/preflight.sh <bot>` validates the bot’s SSOT (hashes, FAISS index, fallbacks, `.status` gate) and builds a vectorstore on demand if it is missing.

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
                             • persona manager & session store
                             • embeddings + FAISS vectorstore
                             • response generation & refusal logic
                             • ElevenLabs TTS + fallbacks
                             • session logging (`scripts/ops/log_session.py`)
```
The `apps.gateway.asgi.PathPrefixer` wrapper keeps FastAPI routes working under the mounted prefix `/api/thevoice`, while Django continues to serve everything else (including admin/auth and the chat template).

### Runtime Modules (V-Series Guarantees)
- **V1 – ElevenLabs Streaming TTS** (`backend/core/tts/service.py`, `backend/api/thevoice/ws_dialog.py`): persona voice IDs from `config/.env` or `bots/thevoice/voice_map.yaml` drive streamed audio responses; successful calls emit `audio_stream_start`/`audio_stream_end` frames.
- **V2 – Fallback Audio & Preload Greeting** (`backend/core/fallback.py`, `backend/api/thevoice/ws_preload.py`, `data/fallbacks/`, `data/preloads/thevoice/`): if TTS fails, persona-specific MP3s are returned; a preload clip plays once per session when the client opens the preload socket.
- **V4 – Session Logging** (`scripts/ops/log_session.py`, `backend/core/memory.py`): every turn writes JSONL records under `data/sessions/thevoice/<date>/`, capturing persona, guard info, fallbacks, and response metadata.
- **V5 – Anti-Probe & Embedding Guard** (`backend/core/guards/ethics.py`, `backend/core/llm/response.py`, `backend/api/thevoice/ws_dialog.py`): prompts flow through `embedding_guard` and anti-probe detectors (Austrix rules + regex) before response generation; probe detections trigger persona-specific refusals or Sun articles.
- **V6 – Composite `io_mode`** (`backend/core/persona/manager.py`, `bots/thevoice/prompts/thevoice_1.0_botprofile.yaml`): Altman/Anand/Young run V2V (voice in/out), while The Sun runs V2T (voice in, structured text out). The UI and routers enforce persona-specific behaviour so users never see both audio and text simultaneously.
- **V7 – Polaris Crisis Analyst** (`backend/api/polaris/*`): single-persona voice service that reuses the shared guardrails, retrieval, and logging stack but skips persona selection. Polaris routes every turn through the same RAG pipeline against `bots/Polaris 1.0/Polaris System Files/`.

### Core Backend Services (where to start in the code)
- **Session & persona state** – `backend/core/persona/manager.py` persists persona choices per session and resolves voice IDs from each bot’s `voice_map.yaml` (The Voice, Polaris, etc.).
- **Conversation memory** – `backend/core/session_memory.py` keeps the last turns per WebSocket session and feeds its summaries/recent dialogue into every LLM path (The Voice personas, Polaris, future bots). Whether the turn runs through Sun editorials, realtime streaming, or legacy fallbacks, GPT-5 now always receives the same rolling context even when retrieval is skipped.
- **Input guards & ethics** – `backend/core/guards/ethics.py` performs embedding guards, anti-probe detection (including PLIM-managed Austrix rules), and returns an `EmbeddingGuardResult` with probe metadata that the routers use for refusals and telemetry; refusal copy lives in `backend/core/guards/refusals.py`.
- **Retrieval** – `backend/core/embeddings.py` decides when to retrieve context, loads FAISS indices via `backend/core/vectorstore/faiss_store.py`, and respects persona routing defined in each bot’s embedding plan (e.g. `bots/thevoice/prompts/thevoice_2.0_embedding_plan.yaml`, `bots/Polaris 1.0/Polaris System Files/polaris_1.0_embedding_plan_EN.yaml`). Markdown chunking now defaults to ~1,200 tokens with a 150-token overlap (`backend/core/chunking/md_chunker.py`); tweak `CHUNK_MAX_TOKENS` / `CHUNK_OVERLAP_TOKENS` in `config/.env` if a persona needs different granularity.
- **Response generation** – `backend/core/llm/response.py` assembles prompts using system overlays, persona instructions, and RAG context, then calls OpenAI ChatCompletions (or deterministic fallbacks).
- **Audio generation** – `backend/core/tts/service.py` streams ElevenLabs audio with persona-aware voice settings and falls back to `backend/core/fallback.py`.
- **Transport** – `backend/api/thevoice/ws_dialog.py` handles interactive conversations; `answer.py` and `ws_stream.py` keep legacy REST/stream flows alive; `asr.py` bridges speech-to-text; `persona_handler.py` records persona selections; `ws_preload.py` delivers intro clips.

## Repository Layout
- `backend/` – FastAPI entry point (`main.py`) and core services under `backend/core/`.
  - `backend/api/thevoice/` – REST + WebSocket routers (`ws_dialog.py`, `asr.py`, `answer.py`, `persona_handler.py`, etc.).
  - `backend/api/schemas.py` – shared Pydantic models (`PersonaRequest`, `InterruptRequest`) reused by FastAPI endpoints.
  - `backend/core/` – subpackages `persona/`, `guards/`, `llm/`, `tts/`, `asr/` encapsulate session handling, guardrails, LLM orchestration, synthesis, and retrieval utilities.
- `server/crownland_site/` – Django project. `chat/views.py` renders the chat UI, `chat/static/chat/home.js` drives the browser-side client.
- `archive/legacy/frontend/thevoice/` – archived static single-page client that can be remounted at `/app/thevoice` by exporting `ENABLE_LEGACY_UI=1`.
- `bots/<bot>/` – prompts, persona profiles, voice maps, embedding index, system hashes (e.g. `bots/thevoice/`, `bots/Polaris 1.0/`).
- `server/crownland_site/chat/static/chat/polaris.js` – lightweight frontend runtime for the Polaris overlay (audio capture/streaming mirroring `home.js`).
- `server/crownland_site/botbuilder/` – Django-Admin-Wizard, der neue Bot-Blaupausen aus Uploads/Pastes erzeugt und unter `bots/<slug>/` plus `env/system_map.yaml` materialisiert.
- `data/` – runtime assets:
  - `data/vectorstore/<bot>/` FAISS indices and metadata (`all/faiss.index`, `meta.json`); new bots such as Polaris can auto-materialise this directory on first retrieval if it is missing.
  - `data/fallbacks/` persona-specific offline audio.
  - `data/preloads/thevoice/` optional preload clips for the welcome screen.
  - `data/sessions/thevoice/` JSONL session logs written by `scripts/ops/log_session.py`.
- `scripts/` – structured tooling: `scripts/ops/` holds deployment & asset maintenance helpers (`preflight.sh`, `log_session.py`, `build_faiss.py`), while `scripts/dev/` bundles local debugging aids (`analyse_full.py`, `debug_routes.py`, `verify_all.py`).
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
- **Blueprint template** – `bots/template_bot/` contains a scaffolded prompt set (system prompt, persona profile, embedding plan/index, anti-Austrix rules, overlays, hashes, `.status`). Follow `docs/operations/bot_blueprint.md` when onboarding a new bot; `scripts/ops/preflight.sh <bot>` now validates the blueprint before startup.
- **Bot-Builder (Admin)** – Im Django-Admin unter `/admin/server_crownland_site_botbuilder/botblueprintdraft/` lassen sich neue Bots per Wizard anlegen. Die Aktion „Blueprint materialisieren“ schreibt `bots/<slug>/prompts/*`, setzt `.status` auf `draft`, berechnet `hashes.yaml` und erweitert `env/system_map.yaml` atomar. Fallback- und Preload-Verzeichnisse unter `data/` werden automatisch angelegt.
- **Bot-Metadaten fürs UI** – Der neue Endpoint `/api/bots/meta` liefert Slug, WS-Prefix, Unit und die Persona-Liste (`output_mode`, `allow_web_search`, Research-Notices). Damit kann das Frontend Bot-/Persona-Buttons dynamisch rendern, ohne YAMLs direkt zu parsen.
- **Gateway-Routing & Katalog** – Das FastAPI-Gateway mountet zur Laufzeit alle Bots aus `env/system_map.yaml` (nur `.status == ready`). Der gleiche Katalog wird unter `/api/bots/meta?ready_only=1` ausgespielt und treibt die dynamischen Launch-Buttons/Persona-Kacheln im UI.

### NeuroTrust (Standalone Bot)
- Port/Unit: läuft separat auf Port 8004 via `crownland@neurotrust.service` (Drop-In `PORT_NEUROTRUST=8004`).
- SSOT: Stimme/Persona in `bots/NeuroTrust 1.0/NeuroTrust System Files/voice_map.yaml` (aktuell ElevenLabs `voice_id: XrExE9yKIg1WjnnlVkGX`, Model `eleven_multilingual_v2`), Hashes in `neurotrust_1.0_hashes.yaml`.
- UI: dedizierte Seite `/neurotrust/` (Gruppe „NeuroTrust Access“ nötig), Frontend-Streaming analog zu TheVoice/Polaris (`static/chat/neurotrust.js` nutzt MSE, fallback auf Buffer).
- Routing: WebSocket `/api/neurotrust/ws/dialog`, ASR `/api/neurotrust/asr`; eingehängt via `env/system_map.yaml` und `backend/api/neurotrust`.
- Assets: Fallback/Preload unter `data/fallbacks/neurotrust/` und `data/preloads/neurotrust/`; Vectorstore unter `data/vectorstore/neurotrust/all/`.
- Retrieval: Turn-spezifische RAG-Gates priorisieren Rechts-/PSD-/Compliance- und Flow-Chunks, limitieren den Kontext (~1.8k chars, Top-4) und skippen Smalltalk, während Governance weiter im Systemprompt verankert bleibt.

## How The Voice Reaches the Django Front-End
1. **Authenticated entry point** – Users sign in via Django (`/accounts/login`). The `chat.home` view (`server/crownland_site/chat/views.py`) renders `home.html` with the user’s name.
2. **Static assets** – `home.html` loads compiled CSS/JS from `server/crownland_site/chat/static/chat/`. The JS bundle (`home.js`) defines the client runtime.
3. **Session handshake** – On load, `home.js` opens `ws://<host>/api/thevoice/ws/dialog`. `ws_dialog.py` accepts the socket, generates a server-side session ID (`sid`), and responds with `{"type":"ready","sid":...}`.
4. **Persona selection** – After the greeting animation the persona grid stays visible. The UI remembers the last choice (`PERSONA_PREF_KEY`) but only posts to `/api/thevoice/persona` once the user actively confirms a persona. `persona_handler.py` resolves the persona (voice vs. text mode) and caches it in `backend.core.persona.session`.
5. **User input – live-first overlay** – The voice overlay now opens directly in the interaction view, auto-selects the stored persona, and resumes microphone consent from `VOICE_PREF_KEY`. Available bots/personas are hydrated from `/api/bots/meta` so any ready entry in `system_map.yaml` shows up without code changes. The legacy start screen is kept only as a “Replay Introduction” fallback; users land in the continuous voice loop immediately. Typed input is still sent directly over the WebSocket. Voice input is recorded in the browser, chunked, and uploaded over the dialog WebSocket (`audio_start` → binary frames → `audio_end`). Once consent is granted and a persona is active, the session runs in a continuous listen/respond loop: `home.js` restarts capture after every bot turn, exposes an interrupt button that sends `interrupt` frames when the user stops playback, and keeps a collapsible text fallback in the footer without pausing the live flow. Live transcripts stay hidden in the default voice-only flow; expanding the text-chat toggle reveals the buffered transcript, while the header/status and mic controls remain pinned above the single scrolling transcript pane. The backend buffers the audio bytes and hands them to the unified ASR pipeline in `backend/core/asr/`: OpenAI Whisper is attempted first, a local faster-whisper CPU model is used as a fallback, and only then does the stub respond. The transcription returns structured latency/cost metadata that is logged and immediately fed back into the response pipeline (no separate HTTP hop). The legacy `POST /api/thevoice/asr` remains available for diagnostics and tooling.
6. **Backend pipeline** – `ws_dialog.py` guards the text (`embedding_guard`), checks for probes/refusals, and gates retrieval through `backend/core/embeddings.should_use_rag()`. Chunk selection now runs inside `asyncio.to_thread`, so the FastAPI event loop stays responsive while FAISS/OpenAI embeddings run. The resulting context feeds into `generate_response()` or precomputed fallbacks.
7. **Outputs**:
   - Voice personas get realtime streaming audio: `backend/core/voice_stream.py` streams OpenAI deltas directly into ElevenLabs' realtime WebSocket, emitting `audio_stream_start`/`audio_stream_end` markers and binary audio frames on the WebSocket. If realtime fails, the service falls back to the legacy HTTP chunk stream or cached MP3 personas.
- Text-only personas (Sun or runtime overrides) now reuse the same `VoiceStreamPipeline` but skip TTS callbacks, emitting only `text_stream_*` frames while staying on the low-latency path.
8. **Telemetry** – `scripts/ops/log_session.py` appends every prompt/response/event to per-session JSONL files via an async-aware background writer (`flush_async_writes()` waits for pending tasks). Beyond ASR metadata es zeichnet `latency_breakdown` (ASR→Guard→RAG→LLM→TTS) inklusive `total_latency_ms`, Zielwerten und `latency_status` auf. Defaults are tuned for the current gpt-4o voice baseline (`LATENCY_FIRST_TOKEN_TARGET_MS=1500`, `LATENCY_TOTAL_TARGET_MS=9000` incl. TTS); override these env vars when benchmarking other models. Prometheus liefert `crownland_rag_latency_seconds`, `crownland_tts_fallback_total` sowie die bestehenden ASR-Metriken unter `/metrics` (gesichert durch `PROMETHEUS_METRICS_TOKEN`; siehe `docs/operations/prometheus.md`).  
   `OPENAI_USE_RESPONSES=0` erzwingt bei Bedarf die alten `chat.completions`-Streams, falls die Responses-API höhere Latenzen verursacht oder GPT-5 nicht aktiv ist.
9. **Fail-safes** – TTS failures fall back to persona MP3s (`backend/core/fallback.py`), probe detections return structured refusals or Sun articles (`backend/core/guards/refusals.py`), and missing RAG context reverts to persona-only copy so the bot never emits raw model defaults.

### Privacy & Audit Logging
- Audio uploads set `x-oa-data-collection-opt-out: true` and are discarded after transcription; no raw microphone data is persisted.
- Web search is only enabled when both bot and persona opt in (`allow_web_search: true` + `realtime_web_search` capability). The flow is now two-phased: the first turn streams only the persona notice (`web_research_pending` event) while a background job runs via OpenAI; the completed result is persisted, injected into the next turn, and logged as `web_research_released` (including reasons, options, notices, `research_turn`, `tool_call_id`, `result_age_ms`). The UI receives `web_research` states `pending` → `ready/complete` to clear the banner once the job finishes. Responses calls register the documented `tools: [{type: "web_search"}]` + `tool_choice: "auto"` alongside `web_search_options` so OpenAI actually performs the lookup; chat.completions deliberately skip the tooling to avoid 400s.
- Session JSONLs remain the audit source of truth; guardrails (anti-probe detections, refusals, telemetry) are logged there as well. Rotate or export them according to your data-retention policy.

The same FastAPI app only mounts `/app/thevoice` when `ENABLE_LEGACY_UI=1` **and** the archived client exists under `archive/legacy/frontend/thevoice`; by default deployments omit the legacy UI. REST fallbacks such as `/api/thevoice/answer` remain for non-WebSocket clients. They now share the session layer with WebSockets: include an `X-Session-ID` header (plus optional `X-Text-Only`) and the response echoes the session id so persona state stays consistent across transports.

## Environment & Configuration
- Key environment variables live in `config/.env`. Do **not** ship real credentials; use placeholders for development.
- **Core**: `APP_PORT`, `PORT`, `ALLOWED_HOSTS`, `DEBUG`, `DJANGO_SECRET_KEY`.
- **Providers**: `OPENAI_API_KEY`, `OPENAI_MODEL` (Default: `gpt-4o`, halte diesen Wert synchron mit `runbook/model_target.yaml`; GPT-5 kann explizit gesetzt werden, wenn verfügbar), `OPENAI_REASONING_EFFORT` (`light|medium|heavy`, Standard `medium` nur relevant für GPT-5 Responses), optional `OPENAI_MAX_COMPLETION_TOKENS` (leerlassen für Default 4096 bei Responses bzw. 800 bei ChatCompletions), `ELEVENLABS_API_KEY`, `ELEVEN_MODEL`, persona-specific `ELEVEN_VOICE_*`. Secrets live in the deployment secret store (`OPENAI_API_KEY_FILE`, `ELEVENLABS_API_KEY_FILE`); only set the plain variables locally.
- **Web search**: `ENABLE_OPENAI_WEB_SEARCH` (default `0`) only enables the feature when the bot/persona explicitly opts in (`allow_web_search: true`) and the bot profile exposes the capability `realtime_web_search`. Polaris is opt-in by default; The Voice personas stay opted out. When active, the backend triggers `web_search_options` for current-events phrasing, consecutive empty RAG hits, or when the vectorstore is older than ~30 days. The research leg now runs asynchronously: the first turn streams only the persona notice and `web_research_pending`, the background job executes via OpenAI Responses/ChatCompletions, and the completed payload is injected into the next turn. Tune scope via `OPENAI_WEB_SEARCH_CONTEXT_SIZE` (`low|medium|high`, default `low`) and optionally `OPENAI_WEB_SEARCH_LOCATION` (`country=CA,region=BC,city=Vancouver`). Session logs still emit `web_research_pending` / `web_research_released`, and the UI now renders persona-defined notices (`research_notice` / `research_status_label` in the persona or bot profiles) instead of a generic “Researching…” banner.
- **Web search**: `ENABLE_OPENAI_WEB_SEARCH` (default `0`) only enables the feature when the bot/persona explicitly opts in (`allow_web_search: true`) and the bot profile exposes the capability `realtime_web_search`. Polaris is opt-in by default; The Voice personas stay opted out. When active, the backend registers `tools: [{type: "web_search"}]` + `tool_choice: "auto"` on Responses API calls and passes `web_search_options` (built from current-events phrasing, consecutive empty RAG hits, stale vectorstore checks). ChatCompletions paths skip the tool to avoid 400s. Tune scope via `OPENAI_WEB_SEARCH_CONTEXT_SIZE` (`low|medium|high`, default `low`) and optionally `OPENAI_WEB_SEARCH_LOCATION` (`country=CA,region=BC,city=Vancouver`, mapped to `user_location: {type: approximate, country, region, city}` in the request). Session logs still emit `web_research_pending` / `web_research_released`, and the UI now renders persona-defined notices (`research_notice` / `research_status_label` in the persona or bot profiles) instead of a generic “Researching…” banner.
- **Voice streaming**: `VOICE_REALTIME_STREAMING` (default `true`) enables the OpenAI→ElevenLabs realtime bridge. Set to `false` to fall back to legacy HTTP chunk streaming; set `ELEVEN_STREAMING=0` to disable streaming entirely. Realtime currently requires `ELEVEN_OUTPUT_FORMAT=mp3_44100_128` (ElevenLabs rejects `webm_opus` handshakes with HTTP 500).
- **ASR**: `ASR_BACKEND` (`openai` default) controls the active pipeline, `WHISPER_CHUNK_SECONDS` / `WHISPER_TIMEOUT_S` tune upstream chunking, `WHISPER_USD_PER_MINUTE` feeds cost projections, and `LOCAL_WHISPER_*` (`MODEL`, `DEVICE`, `COMPUTE_TYPE`, `LANGUAGE`, `BEAM_SIZE`, `BEST_OF`, `VAD`) configure the CPU fallback.
- **Whisper language**: Default is now `OPENAI_WHISPER_LANGUAGE=en` to skip auto-detect; set `OPENAI_WHISPER_LANGUAGE=auto` (or a different locale code) if you need detection/other languages.
- **NeuroTrust task email**: Configure SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`/`SMTP_PASS`, optional `SMTP_FROM`, `SMTP_STARTTLS`) and set a recipient via `NEUROTRUST_TASK_EMAIL_TO` (default from-address can be overridden with `NEUROTRUST_TASK_EMAIL_FROM`). On session finalisation, NeuroTrust emails the admin task bundle (summary + PSD task list) to that address.
- **Behaviour flags**: `TEXT_ONLY`, `TTS_ENABLED`, `PERSONA_SELECTION_REQUIRED`, `PERSONA_TAG_HEADER`, `EMBEDDINGS_USE_OPENAI`.
- **Paths**: `GOVERNANCE_DOCS_DIR`, `CAB_PATH`, `EMBEDDINGS_DIR`, `EMBEDDINGS_INDEX`, `DJANGO_STATIC_ROOT`, etc.
- **Ports**: `PORT` (default 8002 for The Voice) and optional `PORT_<BOT>` overrides such as `PORT_POLARIS=8003` for separate workers.

Production units mount `/run/secrets/crownland/{openai_api_key,elevenlabs_api_key}` and expose them through the `_FILE` variables above so no raw keys reside on disk or in the tracked `.env`.

**Modellwechsel (LLM)** – Standard ist `gpt-4o` (ChatCompletions). Wenn GPT-5 Responses getestet werden sollen, setze `OPENAI_MODEL=gpt-5`, passe `runbook/model_target.yaml` (`expected_model`) und Deployment-Secrets an und führe `scripts/ops/preflight.sh <bot>` aus. Gleiches gilt für einen Rückwechsel auf `gpt-4o`. Preflight bricht bei Mismatch zwischen ENV und Runbook ab.

Änderungen am genutzten LLM erfolgen ausschließlich über `OPENAI_MODEL`. Passe bei einem Modellwechsel sowohl diesen Env-Wert als auch `runbook/model_target.yaml` an, damit Preflight und Telemetrie konsistent bleiben.

For local development clone `config/.env` to a `.env.local` (or similar), replace secrets with your own (either by filling `OPENAI_API_KEY` / `ELEVENLABS_API_KEY` or by pointing the `_FILE` variables to a safe location), and ensure the file is excluded from version control.

The `scripts/ops/preflight.sh` gate re-applies these SSOT paths from env, verifies hashes, checks `.status == ready`, ensures port 8002 is free, validates FAISS/index assets, and now aborts if `OPENAI_MODEL` differs from `runbook/model_target.yaml`; any deviation aborts startup with `[FAIL]`.

## Setup & Local Running
1. **Python environment**
 ```bash
  python3 -m venv venv
  source venv/bin/activate
  pip install -e .[dev]
  # Legacy automation still works: pip install -r requirements-dev.txt
  ```
   Verify that the upgraded OpenAI SDK is present and recent enough (GPT-5 Responses require `>=2.6.0`; für `gpt-4o` reicht ebenfalls diese Version):
   ```bash
   python - <<'PY'
from importlib.metadata import version
print("openai", version("openai"))
PY
   ```
   The reported version must be `>=2.6.0`, damit die `responses`-API für GPT-5 verfügbar ist. Falls dein Account (noch) keinen Zugriff auf GPT-5 hat, belasse `OPENAI_MODEL=gpt-4o` und `runbook/model_target.yaml` auf diesem Wert.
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
   - Validate all configured bots at once with `scripts/ops/preflight.sh all`; the script now enforces `.status == ready` plus optional fallbacks/preloads from `system_map.yaml`.
5. **Start the stack**
   ```bash
   uvicorn apps.gateway.asgi:app --host 127.0.0.1 --port 8002 --reload
   ```
   - Django routes (e.g. `/`, `/admin/`) remain available.
   - FastAPI endpoints are reachable at `/api/thevoice/*`.
6. **Log in and test**
   - Visit `http://127.0.0.1:8002/accounts/login/`, sign in with the superuser (or another account).
   - Navigate to `/` to load the chat UI, pick a persona, and interact.

For production units (systemd services, Docker images) install with `pip install -e .[prod]` to pull in Gunicorn alongside the base runtime stack.

### Voice & ASR
- ElevenLabs streaming requires `ELEVENLABS_API_KEY` and persona voice IDs. Without them, the system falls back to pre-recorded audio in `data/fallbacks`.
- ASR defaults to Whisper via `backend/core/asr/openai_whisper.py` behind the WebSocket pipeline. Tune latency and resilience with `OPENAI_WHISPER_MODEL` (default `whisper-1`), `OPENAI_WHISPER_LANGUAGE` (leave empty for auto-detect, set to `en`/`de`/etc. to force), `WHISPER_CHUNK_SECONDS`, and `WHISPER_TIMEOUT_S`. If the upstream call fails, `backend/core/asr/local_whisper.py` runs a local faster-whisper model on CPU before finally falling back to the deterministic stub in `backend/core/asr/stub.py`. Set `x-oa-data-collection-opt-out: true` on outbound requests to keep audio off OpenAI storage and respect the documented deletion policy.

### Realtime Voice Streaming
- OpenAI tokens are piped directly into ElevenLabs via `VoiceStreamPipeline` (`backend/core/voice_stream.py`). Die Pipeline wählt automatisch die passende Streaming-API: GPT-5 läuft über `AsyncOpenAI.responses.stream(...)` (inkl. `reasoning_effort` & `max_output_tokens`), ältere Modelle behalten `chat.completions`. Audio beginnt weiterhin, sobald der erste Textdelta eintrifft.
- Text fragments are buffered by `_async_text_chunker` (`backend/core/tts/service.py`) and flushed aggressively (`ELEVEN_STREAM_CHUNK_CHARS`, default `60`, overridable via `.env`) so ElevenLabs kann schon während der LLM-Ausgabe sprechen. `ELEVEN_STREAM_MIN_CHARS` (default `16`) bestimmt die Standard-Schwelle; mit `ELEVEN_STREAM_FORCE_FIRST_CHARS` (default `6`) erzwingen wir, dass der allererste Satz sofort rausgeht.
- ElevenLabs realtime chunking respects the provider's 50 ms minimum. Override `ELEVEN_CHUNK_SCHEDULE` (comma-separated milliseconds, default `80,160,240,320`) to tune cadence; any value below 50 ms is automatically clamped.
- The web client streams those chunks straight to the user via `MediaSource` (with an automatic fallback to buffered playback if unsupported), so speech now starts as soon as ElevenLabs begins emitting audio.
- Additional voice bots (e.g. Polaris) reuse the shared streaming handler (`backend/api/voice_stream_handler.py`) and frontend logic (`server/crownland_site/chat/static/chat/*.js`), making it easy to onboard further personas without duplicating TTS plumbing.
- To smoke-test the end-to-end stream locally, export `VOICE_REALTIME_STREAMING=true`, run `uvicorn apps.gateway.fastapi:app`, and issue `curl -N -H "X-Text-Only: false" -H "Accept: audio/mpeg" --data '{"prompt":"Give me a quick status."}' http://127.0.0.1:8002/api/thevoice/answer --output /tmp/out.mp3`. You should hear audio within a few hundred milliseconds of the request rather than after the full completion finishes.

### Retrieval-Augmented Generation
- FAISS indices live under `data/vectorstore/<bot>/all/`. `backend/core/embeddings.py` decides whether to retrieve context (`should_use_rag`) and filters noisy chunks before handing them to the LLM. If a bot (e.g. Polaris) does not yet have a persisted FAISS store, the first retrieval call will autodiscover its sources under `/bots/<bot>/` and materialise `data/vectorstore/<bot>/all/{faiss.index,meta.json}` on the fly.
- Embedding model selection is controlled via `OPENAI_EMBED_MODEL`; if unset, a deterministic hash-based fallback keeps behaviour consistent.
- 2025-10 update: persona routing (`bots/thevoice/prompts/thevoice_2.0_embedding_plan.yaml`) now uses the actual FAISS `category` labels (`core`, `qa`, `architecture`, `collaboration`, etc.). Retrieval immediately picks up the new priorities; re-run the embedding build only if you need deterministic diffing.

### How The Voice Assembles Responses
- **Preflight & asset integrity** – `scripts/ops/preflight.sh thevoice` checks that `bots/thevoice/prompts/hashes.yaml` matches the committed prompt files, that `bots/thevoice/prompts/embedding_index.yaml` can be resolved into archives under `data/embeddings/thevoice/`, and that `data/vectorstore/thevoice/all/{faiss.index,meta.json}` is present before the worker starts. Any mismatch aborts the deployment.
- **Runtime instruction stack** – `backend/core/llm/prompt_assembly.build_system_message()` now injects the **entire** bot systemprompt (no section filtering) from `bots/thevoice/prompts/thevoice_1.0_systemprompt.md`, merges persona overlays from `bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml`, and appends the full CAB/Behaviour/Ethics texts before every LLM call; the system brief itself references the PLIM-controlled files (`thevoice_2.0_system_overlays.yaml`, `thevoice_2.0_response_style.yaml`, `thevoice_2.0_fallback_behavior.yaml`, `thevoice_2.0_anti_austrix_rules.yaml`) that constrain tone, fallbacks, and safety expectations.
- **Safety gate before retrieval** – Incoming text is normalised via `backend/core/guards/ethics.embedding_guard()` and evaluated against anti-probe detectors sourced from `backend/core/chunking/anti_austrix_parser.py` or the built-in regex in `backend/api/thevoice/ws_dialog.py`. The parser now loads PLIM-managed Anti-Austrix rules, logs the matched `detection_class`/pattern, and then triggers persona-aware refusals assembled in `backend/core/guards/refusals.py`, or—in the Sun persona—an editorial refusal article. Refusal copy is defined per detection_class/persona in `config/refusals.yaml`, and the chosen intent is written into session telemetry via `log_session.log_bot_response`.
- **Retrieval routing** – `backend/core/embeddings.select_chunks()` embeds the question, queries the FAISS store in `data/vectorstore/thevoice/all/`, and enforces persona/category priorities from `bots/thevoice/prompts/thevoice_2.0_embedding_plan.yaml` (primary/secondary/optional buckets; safety chunks withheld). If the FAISS store is missing, the module re-chunks the Markdown listed in `embedding_index.yaml` and rebuilds the index deterministically.
- **Preflight vectorstore hydration** – `scripts/ops/preflight.sh <bot>` calls `backend.core.embeddings.ensure_store()` so Polaris and The Voice always start with a consistent FAISS index, even if only raw Markdown embeddings are present.
- **Prompt construction & LLM call** – `backend/core/llm/response.generate_response()` decides whether to use RAG (`should_use_rag`), stitches the retrieved context into the user message, and calls OpenAI Chat Completions with the system prompt described above. Output is sanitised via `backend/core/guards/ethics.guard_output()` and optionally trimmed by `backend/core/llm/concise.trim_text()` when voice conciseness flags are active.
- **Voice & fallback handling** – Persona resolution in `backend/core/persona/manager.py` maps each session to voice IDs defined in `bots/thevoice/voice_map.yaml`. Audio goes through `backend/core/tts/service.generate_tts_audio_for_persona()`; if synthesis fails the fallback policy in `bots/thevoice/prompts/thevoice_2.0_fallback_behavior.yaml` forces playback of the persona-specific MP3 under `data/fallbacks/thevoice/`.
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
- **Benchmark snapshots** – `python3 scripts/ops/benchmark_sessions.py --bot thevoice --root var/sessions --since 2025-11-01` aggregates `latency_breakdown` + ASR cost for recent runs. Stand 2025-11: gpt-4o first token p50/p95 ≈ 1.2 s/1.3 s, total p50/p95 ≈ 7.5 s/9.1 s (TTS-heavy); gpt-5 first token p50/p95 ≈ 12.4 s/25.6 s, total p50/p95 ≈ 19.5 s/34.8 s. ASR liegt bei Ø $0.0015 pro Turn. Passe `LATENCY_*` und Prometheus-Alerts je Modell an, damit Benchmarks nicht permanent rot laufen.
- **Input guard telemetry** – Every entry point (WS dialog/Polaris, REST `/answer`, legacy stream) now emits an `input_guard` event with raw/clean lengths, previews, clipping info, and probe detection details (`probe_detection_class`, pattern, rule version) straight from `embedding_guard()`. Anti-probe hits trigger a paired `anti_probe` event before refusals are sent.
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
  - The Voice REST audio: `curl -sS -X POST http://127.0.0.1:8002/api/thevoice/answer -H 'Content-Type: application/json' -H "X-Session-ID: $(uuidgen)" -d '{"prompt":"Hello"}' --output /tmp/out.mp3` (response headers repeat the `X-Session-ID` you sent).
  - Polaris dialog: `wscat -c ws://127.0.0.1:8002/api/polaris/ws/dialog` (send a prompt, expect judgment-first response + audio frames).
  - Persona ACK (The Voice): `curl -sS -X POST http://127.0.0.1:8002/api/thevoice/persona -H 'Content-Type: application/json' -H "X-Session-ID: <uuid>" -d '{"persona":"young"}'`.
  - WebSocket handshake: ensure `101 Switching Protocols` on `/api/thevoice/ws/{dialog|preload|stream}` and `/api/polaris/ws/dialog`.
  - Embedding state: `curl http://127.0.0.1:8002/api/thevoice/state` → `{"embeddings":{"bound":true,...}}` (Polaris surfaces status via service logs).
- **Common fixes**:
  - Hash mismatch → recompute the relevant `bots/<bot>/..._hashes.yaml` with fresh SHA256 values for system prompt, persona profile, voice map, embedding index.
  - Missing FAISS files → run `scripts/ops/preflight.sh <bot>` (auto-build) or rebuild via `python3 scripts/ops/build_faiss.py --bot <slug> --include-anti-austrix`.
  - Port stuck → preflight kills stale PIDs automatically (`lsof -ti TCP:8002`), but verify only Gunicorn processes remain.
  - Separate ports → if you run multiple `crownland@<bot>.service` instances, set `PORT_<BOT>` in `config/.env` (e.g. `PORT_POLARIS=8003`) and create a systemd drop-in for the instance with an explicit bind so it cannot fall back to the default `PORT`:
    ```bash
    sudo tee /etc/systemd/system/crownland@polaris.service.d/override.conf <<'EOF'
    [Service]
    Environment=PORT=8003
    ExecStart=
    ExecStart=/home/ubuntu/CrownlandAI_new/venv/bin/gunicorn -k uvicorn.workers.UvicornWorker -w 1 --timeout 120 -b ${BIND}:8003 root_asgi:app
    Restart=always
    RestartSec=2
    KillMode=process
    StandardOutput=journal
    StandardError=journal
    EOF
    sudo systemctl daemon-reload
    sudo systemctl restart crownland@polaris.service
    ```

## Testing & Tools
- **CI pipeline** – GitHub Actions (`.github/workflows/ci.yml`) runs bytecode compilation plus `pytest tests/auto`, exporting results to `var/ci/pytest.xml`. Locally mirror the run with `python -m pip install -r requirements-dev.txt` followed by `pytest tests/auto --junitxml=var/ci/pytest.xml`.
- WebSocket smoke tests (`tests/manual/ws_*.py`) exercise persona selection, handshake, and streaming audio.
- Automated pytest suites live in `tests/auto/` (e.g. `tests/auto/test_metrics_endpoint.py`, `tests/auto/test_rag_pipeline.py`) to validate core behaviours.
- WebSocket regression tests (`tests/auto/test_ws_dialog.py`) cover streaming, burst, and longform flows with a deterministic Whisper mock (`tests/helpers/mock_whisper.py`).
- Batch tools in `data/test_runs/` capture historical evaluation runs.
- Aktive Batch-Runs lassen sich im Django-Admin jederzeit mit dem Button „Abbrechen“ beenden; die Management-Command `run_batch` fängt `Ctrl+C` ab und setzt dasselbe Cancellation-Flag für einen sauberen Exit.
- `scripts/fix_meta_json_format.py` and related helpers maintain FAISS metadata consistency.
- `archive/legacy/scripts/verify_bot.py` (run manually) complements `scripts/ops/preflight.sh` by asserting CAB module readiness in staging.

## Operational Notes
- **Service unit files** under `bots/thevoice/` (`*.service`) document systemd deployment configuration.
- **Governance artefacts** in `docs/governance/` (CAB, Behaviour, Ethics) are consumed by `backend/core/llm/prompt_assembly.py` and the ethics layer to enforce contract compliance.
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
