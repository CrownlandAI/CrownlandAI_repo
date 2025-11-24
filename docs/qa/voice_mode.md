# Voice Mode QA Plan

## Scope
- The Voice persona overlay (home overlay, `home.js` consent and status management)
- WebSocket dialogue service (`/api/thevoice/ws/dialog`) including interrupt handling
- ASR integration via OpenAI Whisper (`backend/core/asr/*`)
- Streaming response path (LLM → ElevenLabs realtime TTS)
- Audit / telemetry logging (`scripts/ops/log_session.py`, `var/sessions/<bot>/`)

## Environment Checklist
- `OPENAI_API_KEY` and `OPENAI_WHISPER_MODEL` available; verify quota before test window.
- ElevenLabs credentials present when exercising streaming audio.
- Run `scripts/ops/preflight.sh` to confirm ffmpeg, websockets, and required Python deps.
- Ensure writable session log directory (`export SESSION_LOG_ROOT=var/sessions/thevoice`).
- Browser: latest Chromium/Chrome or Edge; enable microphone and autoplay permissions.

## Functional Scenarios
| Area | Scenario | Validation |
| --- | --- | --- |
| Overlay lifecycle | Launch overlay, dismiss with ESC and backdrop | Focus trap works, WS closes cleanly, status badge resets to `Offline`. |
| Persona choice | Alternate personas quickly | Status badge transitions `Offline → Connecting → Ready`; consent banner resets on persona change. |
| Consent | Accept microphone prompt | Recording auto-starts, `VOICE_PREF_KEY` stored, banner hides, status shows `Listening`. |
| Consent | Decline microphone | Text input focussed, mic button disabled, text toggle shows `Voice Input` option. |
| Interrupt | Press mic while audio plays | Playback stops, `interrupt` event sent, server responds with `{ "type": "interrupt" }`. |
| Text fallback | Toggle text mode via footer button | `Text Chat` → `Voice Input` label swap, consent banner re-appears when re-enabling voice. |
| Privacy messaging | Verify banner + consent copy | `privacy-banner` visible, consent copy mentions OpenAI Whisper. |
| Web research indicator | Ask current-events question with `ENABLE_OPENAI_WEB_SEARCH=1` (Voice + Polaris overlays) | WebSocket emits `web_research` frames; “Researching…” banner/status badge appears and clears after `state=complete/error`. |

## ASR & Whisper Validation
- Upload <5 s and >60 s recordings (WebM/Opus) → check Whisper chunk logging (`[ASR] prepared X Whisper chunk(s)`).
- Force 429 scenario using mocked throttling → expect retry/backoff logs; verify stub fallback when retries exhausted.
- Validate short audio rejection (<2 KB) returns HTTP 422.
- Inspect session JSONL for `asr_result` entries with `backend=openai` and text preview.

## Streaming & Performance
- Run burst test: `python tests/manual/ws_smoke.py --turns 5 --persona altman` (ensures repeated WS sessions remain stable).
- Long-form test: speak für ~90 s; confirm text stream events gefolgt von Audio (`audio_stream_start` → `audio_stream_end`); bei Text-Only-Override dürfen keine Audio-Frames kommen.
- Simuliere schlechte Netzbedingungen (DevTools: 300 ms Latenz, 2 % Packet-Loss) → Playback trotzdem komplett, Statusbanner aktualisiert, kein Client-Crash.
- Prüfe `latency_breakdown` im Session-Log: `first_text_delta_ms` ≤ 1500 ms (gpt-4o Voice) und `total_latency_ms` ≤ 9000 ms (inkl. TTS). `latency_status` muss `ok` bleiben, `latency_breaches` leer; passe `LATENCY_FIRST_TOKEN_TARGET_MS` / `LATENCY_TOTAL_TARGET_MS` an, wenn du GPT-5 benchst (z. B. 26 000 ms / 35 000 ms).
- Führe A/B-Benchmarks für den GPT-4o-Rollback durch: einmal mit `OPENAI_MODEL=gpt-4o` und einmal mit `OPENAI_MODEL=gpt-5` jeweils `python tests/manual/ws_batch_questions.py --turns 10 --persona altman --sleep 0` laufen lassen. Danach `python3 scripts/ops/benchmark_sessions.py --bot thevoice --root var/sessions --since <start>` ausführen; Ergebnisse + Prometheus-Screenshots im QA-Protokoll ablegen.
- Aktueller Snapshot (Sessions ≥2025-11-01): gpt-4o first_token p50/p95 ≈ 1.2 s/1.3 s, total p50/p95 ≈ 7.5 s/9.1 s; gpt-5 first_token p50/p95 ≈ 12.4 s/25.6 s, total p50/p95 ≈ 19.5 s/34.8 s. ASR Ø $0.0015/Turn (p50/p95 1.5 s/5.4 s). Nutze die Werte für die Alert-Schwellen.
- Tracke `crownland_rag_latency_seconds` und `crownland_tts_fallback_total` via Prometheus nach dem Testlauf (neue Alerts in Prometheus-Regeln berücksichtigen); P95 für ASR sollte unter 1.2 s liegen, bei RAG unter 0.6 s.

## Logging & Privacy Checks
- Verify consent decisions recorded: `log_session.log_event(... "type": "consent", ...)` (add instrumentation if absent).
- Confirm `var/sessions/<bot>/YYYY-MM-DD/*.jsonl` contain transcript only (no binary audio, no raw user_id).
- Check `logs/` for ffmpeg errors; confirm they are rotated/cleaned.
- Review README privacy section after changes to ensure instructions align.

## Regression Scripts
- `python tests/manual/test_ws_persona.py` (smoke per persona)
- `python tests/manual/test_ws.py --text-only` (text fallback path)
- `python tests/manual/tts_ws_20.py` (stress TTS streaming)
- Manual Selenium quick check (optional) to ensure banner + consent accessible.

## Exit Criteria
- All functional scenarios pass on Chrome latest + Firefox latest.
- Burst + long-form streaming run without disconnects or stuck loading indicators.
- Session logs show expected consent + ASR entries, no raw audio stored.
- Privacy banner and consent copy verified in staging + production builds.
- Known issues documented with mitigation or follow-up ticket.

## Implementation Notes (2025-11)
- The dialog socket now accepts microphone uploads directly (`audio_start` → binary chunks → `audio_end`). The server buffers the payload, runs Whisper via `backend/core/asr/openai_whisper.py`, dispatches an `asr_transcript` preview, and immediately continues with response generation. The legacy HTTP endpoint is kept exclusively for diagnostics and automated tooling.
- The backend loop uses `WebSocket.receive()` alongside `AudioCaptureState` to enforce configurable limits (`WS_AUDIO_MAX_BYTES`, `WS_AUDIO_MIN_BYTES`) and logs every transcription via `log_session.log_event(... type=\"asr_result\" ...)`.
- The client updates (`home.js`) stream audio over the existing dialog socket and surface ASR progress via `asr_status`/`asr_transcript` messages, keeping the UI responsive while Whisper runs.
- If the WebSocket path fails, QA can still hit `POST /api/thevoice/asr` manually, but production traffic should remain on the socket so ASR/LLM latency stays tightly coupled.
- Retrieval wird via `backend/core/embeddings.should_use_rag()` vor dem Chunk-Pull entschieden; `select_chunks` läuft über `asyncio.to_thread`, damit die Eventloop frei bleibt.
- Text-Only-Overrides laufen durch dieselbe `VoiceStreamPipeline`, senden aber keine Audio-Callbacks – QA erwartet nur `text_stream_*`.
- `scripts/ops/log_session.py` schreibt über einen Hintergrund-Executor; Automation kann `flush_async_writes()` nutzen, um vor Assertions alle Logs zu persistieren.
