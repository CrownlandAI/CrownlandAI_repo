# Gateway Application Architecture

## Purpose
- Stellt eine klar gekapselte Schnittstelle für HTTP- und WebSocket-Verkehr bereit.
- Bündelt Django (UI, Auth, Admin) und FastAPI (Conversational APIs) unter einem ASGI-Dach.
- Ermöglicht Tests & Deployments über stabile Modulpfade (`apps.gateway.fastapi`, `apps.gateway.asgi`).

## Modulübersicht
- `apps/gateway/fastapi.py`
  - Factory `create_app()` setzt Logging, lädt `.env`, bindet die FastAPI-Router (`backend.api.thevoice`, `backend.api.polaris`).
  - Enthält minimale Login-Seiten sowie optionale Legacy-SPA (`/app/thevoice`) basierend auf `ENABLE_LEGACY_UI`.
  - `main()` startet Uvicorn im Dev-Modus (`DEV_HOST`, `DEV_PORT`).
- `apps/gateway/asgi.py`
  - Importiert die FastAPI-App und das Django-ASGI (`server.crownland_site.crownland_site.asgi`).
  - `PathPrefixer` injiziert Mount-Präfixe zurück in `scope["path"]`, sodass FastAPI weiterhin `/api/<bot>` erwartet.
  - `/metrics` liefert Prometheus-Daten (Header-Token oder `PROMETHEUS_METRICS_ALLOW_UNAUTH=1` für Dev).
  - Statische Dateien kommen aus `DJANGO_STATIC_ROOT` oder dem Fallback `server/crownland_site/chat/static`.
- `root_asgi.py` & `backend/main.py` bestehen als Shims und verweisen auf das Paket, damit vorhandene Deployments (`root_asgi:app`, `backend.main:app`) lauffähig bleiben.

## Request-Flow
- **HTTP/WS-Eingang** → `apps.gateway.asgi:app` (z. B. über `uvicorn` oder `gunicorn -k uvicorn.workers.UvicornWorker`).
- **Routing**:
  - `/` + `/admin/` + UI-Assets → Django.
  - `/api/thevoice/*`, `/api/polaris/*` → FastAPI-Router.
  - `/metrics` → Prometheus Endpunkt (kosten/Latenz).
  - `/static/*` → Starlette `StaticFiles`.
- **WebSocket Voice Mode**:
  - Client sendet Audioframes an `/api/<bot>/ws/dialog`.
  - FastAPI piped Audio → `backend/core/asr/openai_whisper.transcribe_chunked`.
  - Whisper-Timeout + Chunk-Limits konfiguriert über `.env`.
  - Ergebnisse, Guardrails, TTS → Streams zurück zum Client.

## Whisper-Integration auf einen Blick
- Remote Whisper (`whisper-1`) als Standard (`OPENAI_WHISPER_MODEL`, Sprache optional via `OPENAI_WHISPER_LANGUAGE`, leer = Auto-Detection).
- Chunking (`WHISPER_CHUNK_SECONDS`, default 9 s) verhindert große Uploads; Timeouts (`WHISPER_TIMEOUT_S`, default 30 s) aborten lange Sessions.
- Header `x-oa-data-collection-opt-out: true` deaktiviert Provider-Logging; Sessions werden nur als Hash + Metadaten in `var/sessions/...` abgelegt.
- Bei Fehlern greifen fallback pipelines:
  1. Lokale faster-whisper CPU (`backend/core/asr/local_whisper.py`).
  2. Deterministischer Stub (`backend/core/asr/stub.py`) für QA.
- Kosten/Latenz werden via `crownland_asr_cost_usd_total` und `crownland_asr_latency_seconds` beobachtet; Thresholds siehe `docs/qa/voice_mode.md`.
