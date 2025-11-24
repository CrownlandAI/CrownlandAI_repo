# CrownlandAI – „The Voice“ Ablaufstruktur (Perlenkette)

Stand: 2025-10 — Dieses Markdown-Dokument ersetzt die ältere LibreOffice-Fassung und beschreibt die produktive Pipeline nach der GPT-5-Umstellung. Es bildet die komplette Perlenkette vom Browser-Event bis zur protokollierten Antwort ab.

## 1. Einstieg & Sitzung
- **UI**: Authentifizierte Nutzer landen auf `home.html` (`server/crownland_site/chat/templates/chat/home.html`).
- **Handshake**: `home.js` öffnet `ws://<host>/api/thevoice/ws/dialog`. Der Handler (`backend/api/thevoice/ws_dialog.py`) vergibt `sid`, prüft Flags (`TEXT_ONLY`, Persona) und startet den kontinuierlichen Voice-Loop.
- **Consent & Persona**: Persona-Auswahl via `POST /api/thevoice/persona` → `backend/core/persona/manager.py`. Mikrofonfreigabe wird über `VOICE_PREF_KEY` gespeichert und sofort wiederhergestellt.

## 2. Audioaufnahme & ASR
- **Streaming-Aufnahme**: Der Browser zeichnet Mikrofon in Chunks auf (`home.js`, RMS-basierte Silence-Detection) und schickt Binärframes über den Dialog-WebSocket (`audio_start`/`audio_end`).
- **ASR-Pipeline**: `backend/core/asr/openai_whisper.py` erhält die Chunks und ruft zuerst OpenAI Whisper (`OPENAI_WHISPER_MODEL`, Sprache fest `en`).
- **Fallbacks**: Bei Fehlern → lokaler `faster-whisper` (`backend/core/asr/local_whisper.py`) → deterministischer Stub (`backend/core/asr/stub.py`). Kosten- und Latenzdaten fließen in `scripts/ops/log_session.py`.

## 3. Guards & Anti-Probe
- **Embedding Guard**: `backend/core/guards/ethics.embedding_guard` filtert manipulative oder verbotene Inhalte frühzeitig. Anti-Austrix-Signale landen in Telemetrie & Session-Logs.
- **Intent Detection**: `_is_identity_or_relationship()` + `anti_probe.is_probe_question` (Regelwerk `bots/thevoice/prompts/thevoice_2.0_anti_austrix_rules.yaml`) entscheiden, ob ein Refusal-Flow oder ein Sun-Artikel ausgespielt wird.
- **Persona Refusals**: `backend/core/guards/refusals.py` liefert persona-spezifische Antworttexte inkl. Telemetrie (`log_session.log_bot_response`).

## 4. Retrieval & Kontext
- **Entscheidung**: `backend/core/embeddings.should_use_rag()` prüft Heuristiken (Fragetyp, Persona) und bestimmt, ob Kontext nachgeladen wird.
- **Chunk-Auswahl**: `backend/core/embeddings.select_chunks()` greift auf FAISS (`data/vectorstore/<bot>/all/`) zu. Kein `retriever.py` mehr – alle Pfade leben im Embeddings-Modul.
- **On-the-fly-Rebuild**: Fehlt der FAISS-Store, `_build_store_from_sources()` rekonstruiert ihn aus Markdown-Quellen (`backend/core/embeddings.py` Zeilen 240–420) und legt `faiss.index`/`meta.json` neu an.
- **Kontextaufbereitung**: `backend/core/embeddings.get_context()` konsolidiert die Top-K Chunks und liefert sie an die LLM-Schicht.

## 5. LLM-Orchestrierung (GPT-5)
- **System Stack**: `backend/core/llm/prompt_assembly.build_system_message()` zieht den vollständigen Systemprompt (ohne Abschnitts-Filter), Persona-Profil und komplette Governance-Dokumente (CAB/Behaviour/Ethics) vor jeder LLM-Anfrage zusammen.
- **Responses API**: GPT-5 läuft über `AsyncOpenAI.responses.stream(...)` bzw. `OpenAI.responses.create(...)` mit `OPENAI_REASONING_EFFORT` (`light|medium|heavy`) und dynamischem Token-Limit (`OPENAI_MAX_COMPLETION_TOKENS`, default 4096).
- **Temperatursteuerung**: `backend/core/openai_utils.resolve_chat_temperature()` sendet keinen Temperature-Wert für GPT-5 (locked defaults), ältere Modelle behalten konfigurierbare Temperaturen.
- **Sun-Modus**: Persona „Sun“ erzeugt strukturierte Editorials (`SunArticle`) – fällt bei Probe-Erkennung auf deterministische HTML-Blöcke zurück.

## 6. Ausgabe & TTS
- **Text-Streaming**: `VoiceStreamPipeline` (`backend/core/llm/voice_stream.py`) leitet Textdeltas direkt an ElevenLabs WebSocket. Für GPT-5 werden Responses-Events (`response.output_text.delta`) konsumiert; ältere Modelle nutzen weiterhin ChatCompletion-Chunks. Text-only Personas (Sun oder Live-Override) durchlaufen dieselbe Pipeline, überspringen jedoch Audio-Callbacks und senden ausschließlich `text_stream_*`.
- **Audio-Fluss**: `backend/core/tts/service.py` chunked Text (`_async_text_chunker`) und sendet ihn an ElevenLabs Realtime. Interrupts (`interrupt`-Frame) stoppen sowohl Text als auch Audio sofort. Für den Legacy-Fallback (`generate_tts_audio_for_persona`) existiert eine async-Hülle, damit der Eventloop nicht blockiert.
- **Fallback Audio**: Bei TTS-Fehlern greifen persona-spezifische MP3s (`data/fallbacks/<persona>/`); das Ereignis wird als `tts_fallback` protokolliert und via Prometheus gezählt.
- **Responses vs. Chat Completions**: Setze `OPENAI_USE_RESPONSES=0`, um die klassischen `chat.completions` zu erzwingen, falls das Responses-Streaming höhere Startlatenzen verursacht. `=1` erzwingt die Responses-API; Standard `auto` richtet sich nach dem Modellpräfix (`gpt-5*` → Responses).

## 7. Logging & Monitoring
- **Session Logs**: `scripts/ops/log_session.py` schreibt JSONL nach `var/sessions/<bot>/<session>.jsonl` (Prompt, Persona, Guard-Daten, Kosten, `latency_breakdown` ASR→Guard→RAG→LLM→TTS, Tokenverbrauch). Async-Kontexte werden über einen Hintergrundschreiber entkoppelt; `flush_async_writes()` wartet auf ausstehende Flushes.
- **Prometheus**: `/metrics` liefert u. a. `crownland_asr_latency_seconds`, `crownland_rag_latency_seconds`, `crownland_tts_fallback_total`, `crownland_asr_cost_usd_total`; Zugriff via `PROMETHEUS_METRICS_TOKEN`.
- **Diagnostics**: `scripts/ops/run_batch.py` + Admin-Dashboard erlauben Batch-Runs, Abbruch und Audit, während Anti-Probe-Ereignisse separat markiert werden (`type: anti_probe`).

## 8. Notfallpfade & Rollback
- **LLM-Fallback**: Fehlt ein API-Key → Persona-Profile liefern deterministische Antworten (inkl. Identity-/Relationship-Text).
- **RAG-Fallback**: Wenn weder Kontext noch FAISS verfügbar sind, nutzt der Guard das Persona-Profil und markiert den Turn als „grounding: none“.
- **Modell-Rollback**: Für Regressionen `OPENAI_MODEL=gpt-4o`, `runbook/model_target.yaml` aktualisieren und Preflight erneut ausführen (`scripts/ops/preflight.sh <bot>`).

---

### Referenzen
- `backend/core/embeddings.py`
- `backend/core/llm/response.py`, `backend/core/llm/voice_stream.py`
- `backend/core/guards/ethics.py`, `backend/core/guards/refusals.py`
- `scripts/ops/log_session.py`, `scripts/ops/preflight.sh`
