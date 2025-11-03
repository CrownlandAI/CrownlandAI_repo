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

## ASR & Whisper Validation
- Upload <5 s and >60 s recordings (WebM/Opus) → check Whisper chunk logging (`[ASR] prepared X Whisper chunk(s)`).
- Force 429 scenario using mocked throttling → expect retry/backoff logs; verify stub fallback when retries exhausted.
- Validate short audio rejection (<2 KB) returns HTTP 422.
- Inspect session JSONL for `asr_result` entries with `backend=openai` and text preview.

## Streaming & Performance
- Run burst test: `python tests/manual/ws_smoke.py --turns 5 --persona altman` (ensures repeated WS sessions remain stable).
- Long-form test: speak for ~90 s; confirm text stream events followed by audio stream (monitor `audio_stream_start` → `audio_stream_end`).
- Simulate poor network (DevTools: 300 ms latency, 2% packet loss) → ensure playback completes, progress banner updates, and no client crash.
- Record max latency from user stop recording → first TTS byte; target < 4.5 s.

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
