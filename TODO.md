# TODO-Plan – Voice-Mode, Whisper & Repo-Aufräumarbeiten

## Paket A – OpenAI Whisper fest verankern
- [x] Prüfen, dass der bestehende `OPENAI_API_KEY` Audio-Endpunkte nutzen darf und im Deployment-Secret hinterlegt ist (`config/.env`, `config/.env.example`).¹
- [x] Limits & Kosten festhalten (`whisper-1`: $0.006/Minute, 25 MB Upload-Limit, unterstützte Formate WAV/MP3/MP4/M4A/FLAC) und im Runbook dokumentieren (`runbook/model_target.yaml`).²
- [x] Datenschutz-/Auftragsverarbeitung prüfen: Logging-Opt-out setzen (`x-oa-data-collection-opt-out: true`), Löschfristen definieren, Privacy-Abschnitt im README ergänzen (`README.md`).
- [x] Konfigurierbare Defaults einführen (`OPENAI_WHISPER_MODEL`, `WHISPER_CHUNK_SECONDS`, `WHISPER_TIMEOUT_S`) inkl. `.env.example` und Settings-Layer in `backend/core/openai_utils.py`.
- [x] Whisper-Sprache konfigurierbar halten, Default jetzt Auto-Detection (`OPENAI_WHISPER_LANGUAGE`, `backend/core/asr/openai_whisper.py`).

## Paket B – Backend-Integration & Streaming-Fluss
- [x] Abstrakte ASR-Fassade in `backend/core` aufsetzen (z. B. `core/asr/__init__.py`), Whisper-Client als primäre Implementierung hinterlegen, bisherigen Stub durch `backend/core/asr/stub.py` ablösen.³
- [x] Request-Pipeline anpassen: Audio-Uploads in `backend/api/thevoice/ws_dialog.py` Stückeln, Whisper via `POST /v1/audio/transcriptions` ansprechen, Zwischenstände zurück in `backend/core/llm/response.py`.
- [x] Error-Handling & Monitoring ergänzen: Retries bei 429, Kosten- und Latenzmetriken publizieren (`scripts/ops/log_session.py`, Prometheus-Hooks), Fallback auf lokale CPU-Whisper vorbereiten.
- [x] Whisper-Client säubern: `response_format="text"` verursacht JSONDecode-Warnungen im OpenAI-SDK; dedizierte Response-Behandlung oder Logging-Filter implementieren.
- [x] Prometheus-Integration produktiv machen: `/metrics` Endpunkt absichern, Scrape-Config für Deployment definieren, grundlegende Alerts (Latency/Errors) aufsetzen.
- [x] End-to-End-Tests (Streaming/Burst/Longform) in `tests/test_ws*.py` erweitern, Mock-Recorder für Whisper einführen.
- [x] Legacy-REST-Pfad `/api/thevoice/answer` auf Session-Layer heben (`backend/api/thevoice/answer.py:66-104` → `persona_manager.current(session_id)`, Session-ID-Handling, Guard-Telemetrie) und mit der Streaming-Implementierung konsolidieren.

## Paket C – Gesprächsmodus & UI-Verhalten
- [x] Onboarding-Schritte im Start-Overlay ausblenden, solange die Begrüßungsanimation läuft (`home.js`), damit nichts in die Animation rutscht.
- [x] Silence-Detection im Browser dynamisch kalibrieren (`home.js`) – RMS-basierte Schwelle mit Noise-Floor & Mindestaufnahmedauer.
- [x] Nutzerfluss finalisieren (`server/crownland_site/chat/templates/chat/home.html` & `home.js`): Auto-Mikrofonstart nach Consent, Interrupt-Regeln, dezenter Textchat-Button als Fallback.
- [x] Voice-Animation verfeinern (`home.css`/`home.js`): Grauer „Denkt“-Ring mit langsamer Rotation, sofortiges Triggern bei ElevenLabs-Streaming.
- [x] Privacy-Messaging im UI platzieren (`server/crownland_site/chat/templates/chat/base.html`), Hinweis auf Audio-Verarbeitung durch OpenAI.
- [x] QA-Plan festzurren: Latenzbenchmarks, Paketverlust-Simulation, Kosten-Drift, dokumentiert im neuen QA-Runbook (`docs/qa/voice_mode.md`).
- [x] Live-Chat als Defaultfluss ausrollen (`server/crownland_site/chat/static/chat/home.js`, `home.html`, `home.css`):
  - Overlay direkt in den laufenden Voice-Modus führen (Persona-Auswahl optional, Start-Button/Onboarding überspringen, Animation ab Bildschirmöffnung aktiv).
  - Persistente Mikrofonfreigabe nutzen (`VOICE_PREF_KEY`); nur einmalig nach Consent fragen und anschliessend automatisch mit Aufnahme starten.
  - Kontinuierliches Hören/Antworten: Animation behält Voice-Visualizer, wechselt zwischen „hört zu“ und „spricht“, TTS-Interrupt bleibt möglich, Aufnahme soll nach Bot-Antwort sofort weiterlaufen.
  - Text-/Button-UI als Fallback verfügbar halten (z. B. einklappbarer Bereich), ohne den Live-Flow zu unterbrechen.
  - Sicherstellen, dass User jederzeit unterbrechen kann (manuelles Stopp-Signal sendet `interrupt`, UI spiegelt Status), Logging/Consent-Events weitergeführt werden.

## Paket D – Repository-Hygiene & Struktur
- [x] Laufzeit-Artefakte bündeln: `batch_results*`, `diag_*`, Logs, Tempfiles, `static_root/` und Session-JSONLs sind jetzt unter `var/` einsortiert; Pfade in Skripten/Tests angepasst und `.gitignore` aktualisiert.
- [x] SQLite-Datei aus Repo entfernen (`server/crownland_site/db.sqlite3`), Persistenz nur via `var/db/` oder Docker-Volume.
- [x] Legacy-Code separieren: `legacy/` und doppelte Backend-/Frontend-Strukturen archivieren oder in Subrepo auslagern; Deploy-Skripte aktualisieren, damit nur aktueller Stack verwendet wird.
- [x] Dokumente harmonisieren: Governance-Dokumente nach `docs/governance/`, Arbeitsabläufe nach `docs/operations/` verschoben und README-Dokumentationskarte ergänzt.
- [x] Virtuelle Umgebung & lokale Tooling-Dateien prüfen (`venv/`, `env/`, `__pycache__/`), `.gitignore` um `.pytest_cache/` und ähnliche Artefakte ergänzt.
- [x] Deployment-Konfigurationen nachziehen: `config/.env` und Secrets im Deployment auf `docs/governance`-Pfade anpassen, hinterlegte Provider-Keys rotieren und nur noch via Secret-Store ausrollen.

## Paket E – Backend-Modularisierung & Packaging
- [x] `backend/core` in logischere Subpackages gliedern (`core/asr`, `core/tts`, `core/llm`, `core/persona`, `core/guards`), Imports bereinigen, interne APIs dokumentieren.
- [x] Gemeinsame Modelle/Schemas konsolidieren (`backend/api/thevoice/models.py`, `backend/api/polaris`), FastAPI-Pydantic-Modelle zentralisieren.
- [x] Packaging modernisieren: `pyproject.toml` (PEP 621) einführen, Abhängigkeiten aus `requirements.txt` übernehmen, Dev/Prod-Extras definieren.
- [x] `root_asgi.py` + `backend/main.py` in ein `apps/gateway`-Paket überführen, um Django/FastAPI-Einstiege sauber zu kapseln.

## Paket F – Tooling, Tests & Ops
- [x] Skripte ordnen (`scripts/` vs. `legacy/scripts/`): nach Zweck kategorisieren (`scripts/ops`, `scripts/dev`), README im Ordner mit Nutzungshinweisen (`scripts/README.md`).
- [x] Tests aufräumen: manuelle WS-Utilities (`tests/ws_*`) in `tests/manual/`, Audio-Files (`tests/tts_test_young.wav`) in `tests/assets/`, automatisierbare Tests in `tests/auto/`.
- [x] GitHub Actions oder CI-Pipeline ergänzen (Lint, Tests, Smoke), Artefakte nach `var/ci/` schreiben.
- [x] Dokumentation aktualisieren: Architekturübersicht (`docs/architecture/`), Betriebs-Playbook (`runbook/`), neue Whisper-Integration beschreiben.
- [x] Perlenkette-Dokumentation (`docs/operations/2025-09-20_Ablaufstruktur_The_Voice.*`) an aktuelle Retrieval-/Guard-Implementierung anpassen (kein `retriever.py`, FAISS-Rebuild-Fallback in `backend/core/embeddings.py:240-420`, tatsächliche Anti-Probe-Erkennung).

## Paket G – GPT-5 & Live-Webrecherche
- [x] Zugang + SDK-Upgrade klären: sicherstellen, dass das Projekt Zugriff auf `gpt-5` (kein Mini) erhält und `requirements.txt` auf `openai>=2.6.x` angehoben wird (inkl. Pipfile/`pip-compile`, Docker-Images, `scripts/ops/preflight.sh`).⁴
- [x] Default-Modell tauschen: `OPENAI_MODEL` in `.env`, `.env.example`, `runbook/model_target.yaml`, `README`, `runbook/runbook_main.md` sowie Codepfade (`backend/core/llm/response.py`, `backend/core/llm/voice_stream.py`, `backend/core/chunking/md_chunker.py`, `scripts/ops/build_faiss_thevoice.py`, `legacy/agent/gpt_interface.py`) auf `gpt-5` heben; Rollback-Strategie dokumentieren.
- [x] Reasoning-/Streaming-Parameter prüfen: `resolve_chat_temperature` und die Streaming-Pipeline (`backend/core/llm/voice_stream.py`) auf `reasoning_effort`, `max_completion_tokens` und die neuen Tokenlimits von GPT-5 anpassen; Evaluieren, ob wir auf das `responses`-Streaming wechseln müssen oder `chat.completions` beibehalten können.⁵
- [ ] Kosten-/Latenzbenchmarks fahren: Belastungstests für Voice (WS) und Sun-Artikel (`backend/core/llm/response.py`, `scripts/ops/log_session.py`) gegen GPT-5 laufen lassen; Ergebnisse im Runbook ergänzen und Alerting-Schwellen anpassen.
- [x] Live-Webrecherche integrieren: `web_search_options` (Kontextgröße niedrig, Standort optional) nur dann setzen, wenn Guardrail/Heuristik „aktuelle Lage?“ triggert oder RAG leer läuft; Feature-Toggle (`ENABLE_OPENAI_WEB_SEARCH`), Logging (`scripts/ops/log_session.py`), sowie UI-Hinweis (`server/crownland_site/chat/templates/chat/home.html`, `home.js`) ergänzen.
  - `backend/core/llm/response.py:330-376` & `backend/core/llm/voice_stream.py:87-199`: Recherche-Statusflag einziehen, das bei aktiver Websuche sofort eine persona-konforme Zwischenmeldung ("Ich recherchiere gerade …") zurückgibt und weitere Persona-Ausgaben sperrt, bis das Flag zurückgesetzt wurde.
  - `server/crownland_site/chat/static/chat/home.js:1` ff.: UI-Signal „Research in progress" implementieren, Audio-Zwischenausgabe synchron abspielen lassen und nach Abschluss automatisch weiterführen.
  - `scripts/ops/log_session.py:1` ff.: Telemetrie-Event `web_research_pending`/`web_research_released` loggen, damit Batch- und Live-Analysen den Zustand nachverfolgen können.
- [ ] Compliance & Prompts: Persona-Profile (`bots/<bot>/prompts/*.yaml`) um Hinweise zu Live-Recherche erweitern, Datenschutz-Abschnitt im README aktualisieren und Audit-Logs für jeden Web-Suchlauf ablegen (`var/sessions/...`).


## Paket H – Prompt-Governance & Guardrails
- [ ] Systemprompt-Zusammenstellung auditieren: `backend/core/llm/prompt_assembly.py:74-161` so erweitern, dass komplette Bot-Systemprompts plus vollständige CAB/BR/EC-Blöcke (nicht nur Kurzfassung) injiziert werden, damit jede Antwort konstant auf das Vertragspapier zurückgreifen kann und Drift verhindert wird; Dokumentation in `runbook/model_target.yaml` und den Architektur-Overviews (`data/embeddings/thevoice/CrownlandAI_Architecture_Overview.md`) synchron halten.
  - `docs/governance/CAB_1.2_EN.txt`, `docs/governance/Crownbot-Behaviour_1.2_EN.txt`, `docs/governance/crownland-ethics-core_EN.txt`: Inhalte strukturiert in die Systemmessage aufnehmen (Abschnitte komprimieren statt zu droppen) und automatisierte Checks (`tests/test_prompt_assembly.py`) hinzufügen.
  - `backend/core/llm/voice_stream.py:158` & `backend/core/llm/response.py:360`: sicherstellen, dass alle Call-Sites die erweiterte Systemmessage übernehmen und nicht erneut kürzen.
- [ ] Anti-Austrix-Personareaktionen verifizieren: sicherstellen, dass die in Visual Studio gepflegten Beispielantworten pro Persona mit den Refusal-Flows konsistent sind.
  - `backend/core/chunking/anti_austrix_parser.py:1`: Parser implementieren (derzeit nur Kommentar), der `detection_classes` aus `bots/thevoice/prompts/thevoice_2.0_anti_austrix_rules.yaml` lädt und `_IS_PROBE` strukturierte Intent-Daten liefert.
  - `backend/api/thevoice/answer.py:135-205` & `backend/core/guards/refusals.py:33-110`: Persona-spezifische Mustertexte (Visual-Studio-Vorlage) in `config/refusals.yaml` einpflegen und Response-Routing so anpassen, dass Intent (`detection_class`) bestimmt, welche Beispielantwort ausgespielt wird; Telemetrie (`log_session.log_bot_response`) um Intent-Feld erweitern.
- [x] Batch-Test-Adminsteuerung erweitern: dem Admin-Interface einen „Abbrechen“-Button spendieren, damit laufende Batch-Runs (vgl. Dashboard Screenshot) vorzeitig gestoppt werden können; Backend-Endpunkt + Statuswechsel implementieren und Session-Logs sauber schließen.
  - `server/crownland_site/telemetry/admin.py:205-278`: Admin-UI um „Abbrechen“-Button + View erweitern, die `STATUS_ABORTED` setzt und ein Cancellation-Flag im Runner signalisiert.
  - `server/crownland_site/telemetry/batch_runner.py:290-360`: Cancellation-Flag (`threading.Event`) integrieren, Async-Loops abbrechen und `run.finished_at` + Logs sauber finalisieren.
  - `server/crownland_site/chat/management/commands/run_batch.py:8-120`: CLI-Ebene um Abbruchsignal erweitern und Tests für Cancel-Pfad ergänzen.
- [ ] Input-Guard erweitern: `backend/core/guards/ethics.embedding_guard` um Anti-Probe-Signale (z. B. aus Anti-Austrix-Regeln) anreichern, damit manipulatives Verhalten früh erkannt und dokumentiert wird; Tests + Telemetrie ergänzen.

## Paket E – Latenzpfad im Dialog-WebSocket senken
- [x] Retrieval & RAG gate refactor  
  `backend/api/thevoice/ws_dialog.py:470-520`, `backend/core/embeddings.py`  
  - Vor dem Aufruf von `embeddings.select_chunks` konsequent `should_use_rag(filtered_text)` prüfen; Persona-Memory (`SessionMemory.build_augmented_prompt`) nur bei positivem Gate erweitern.  
  - Remote-Embedding-Call (`embed_query` → `OpenAI.embeddings.create`) über `asyncio.to_thread` entkoppeln oder auf `AsyncOpenAI` wechseln, sodass der FastAPI-Eventloop während des RAG-Pulls nicht blockiert.  
  - Telemetrie ergänzen: `log_session.log_event(..., {"type":"retrieval_latency","ms":...,"chunks":len(chunks)})` + Prometheus-Gauge (`crownland_rag_latency_seconds`).
- [x] Text-Only-Streaming vereinheitlichen  
  `backend/api/thevoice/ws_dialog.py` (`text_only_override`-Pfad), `backend/core/llm/voice_stream.py`, `backend/core/llm/response.py`  
  - Für Text-Personas (Sun, `text_only` Overrides) `VoiceStreamPipeline` ohne TTS nutzen: Audio-Callbacks stummschalten, Text-Callbacks weiterverwenden, erste `text_stream_delta` < 300 ms nach LLM-Start als Akzeptanzkriterium.  
  - Übergangsweise (`fallback`) die sync `generate_response`-Calls über `asyncio.to_thread` kapseln, bis die Shared-Pipeline steht.  
  - Regressionstest ergänzen (`tests/auto/test_ws_dialog.py`): neuer Case prüft text_stream_* Frames und garantiert, dass `ws.send_json` nicht blockiert.
- [x] ElevenLabs-Fallback asynchronisieren  
  `backend/api/voice_stream_handler.py:240-280`, `backend/core/tts/service.py`  
  - Sync-POST in `generate_tts_audio_for_persona` via `asyncio.to_thread` ausführen; REST-Endpunkte behalten die bestehende Signatur.  
  - Optional neuen Helfer `async_generate_tts_audio_for_persona` bereitstellen, den `handle_voice_turn` bevorzugt nutzt.  
  - Fallback-Telemetrie erweitern (`log_session.log_event(..., {"name":"tts_fallback","latency_ms":...})`, Prometheus-Counter `crownland_tts_fallback_total`).
- [x] Latenz-Breakdown instrumentieren  
  `backend/api/thevoice/ws_dialog.py` (ASR→Guard→RAG→LLM→TTS), `scripts/ops/log_session.py`, `README.md`, `docs/operations/2025-09-20_Ablaufstruktur_The_Voice.md`, `docs/qa/voice_mode.md`  
  - Messpunkte mit `time.perf_counter()` pro Stage erfassen, Event `{"type":"latency_breakdown","stages":{"asr":...,"guard":...}}` als JSONL schreiben.  
  - README + Runbook um neuen Latenzpfad ergänzen; QA-Plan mit Zielwerten (<1.8 s End-to-End, <400 ms vom ASR-Result bis zum ersten Bot-Token) versehen.
- [x] Optional: Session-Log-Puffer evaluieren  
  `scripts/ops/log_session.py`, `server/crownland_site/telemetry/django_bridge.py`  
  - Async-Queue/BG-Task evaluieren, um I/O vom Eventloop zu entkoppeln (Gewinn ~10–20 ms).  
  - Sicherstellen, dass Django-Bridge weiter „best effort“ bleibt (Fehler dürfen Runtime-Fluss nicht stoppen), Tests für Flush/Shutdown ergänzen.

## Paket I – Bot-Blaupausen & Admin-Generator
- [ ] Bot-Blaupausen spezifizieren: SSOT-Struktur für neue Bots festlegen und dokumentieren.
  - `backend/core/paths.py:92-209`, `env/system_map.yaml:1-41`: verpflichtende Felder definieren (prompts_dir, systemprompt, persona_profile, hashes_file, voice_map, embedding_index, embedding_plan, optionale fallbacks/preloads) und per Dataclass/Pydantic (z. B. `backend/core/bots/blueprint.py`) validieren.
  - Templates unter `bots/<slug>/prompts/` vorbereiten (inkl. `*_systemprompt.md`, `*_persona_profile.yaml`, `*_embedding_plan.yaml`, `*_anti_austrix_rules.yaml`, `system_overlays.yaml`, `hashes.yaml` mit sha256-Platzhaltern) und `.status`-Gate verlangen (`ready`).
  - Begleitverzeichnisse standardisieren (`data/embeddings/<slug>/`, `data/vectorstore/<slug>/all/`, `data/fallbacks/<slug>/`, `data/preloads/<slug>/`) und Runbook-Doku (`docs/operations/bot_blueprint.md`) ergänzen, wie Anti-Austrix-CAB und Embeddings gepflegt werden.
- [ ] Django-Admin-Wizard bauen, der anhand der Blaupause neue Bots anlegt.
  - Neue App z. B. `server/crownland_site/botbuilder`: Model + Form für Bot-Metadaten, Persona-Setups, Voice-IDs und Datei-Uploads (Systemprompt, Persona-Profile, Embedding-Plan, Anti-Austrix-Regeln, Voice-Map, Hashes).
  - Admin-Ansicht (analog `server/crownland_site/telemetry/admin.py:1-278`) mit Schritt-für-Schritt-Wizard: (1) Basisdaten/Slug, (2) Persona-Definition, (3) Dateien hochladen oder als Text einfügen (mit PLIM-Hints), (4) Embedding-Dokumente hochladen, (5) Abschlussübersicht + `.status` auf `draft`.
  - Nach Speichern Assets unter `bots/<slug>/` sowie `data/embeddings/<slug>/` materialisieren, `hashes.yaml` initial berechnen, `env/system_map.yaml` transaktional erweitern und Rollback bei Fehlern implementieren.
- [ ] Generische Embedding-/Vectorstore-Pipeline bereitstellen.
  - `scripts/ops/build_faiss_thevoice.py:1-108` in modulare CLI (`scripts/ops/build_faiss.py --bot=<slug>`) überführen; `backend/core/embeddings.ensure_store` nutzen, um Uploads in `data/embeddings/<slug>/` zu chunkieren und FAISS-Stores zu erzeugen.
  - Anti-Austrix-Quellen (`category: anti-austrix`) separat verarbeiten, Meta (`meta.json`) mit Persona-/Kategorie-Mapping synchronisieren und Legacy-Pickle-Fälle über `scripts/ops/fix_meta_json_format.py` absichern.
  - Builder nach Admin-Wizard optional automatisch ausführen und Ergebnis (Chunk-Zahl, Dim, Hashes) protokollieren (`scripts/ops/log_session.py`, Admin-Flash-Messages).
- [ ] Laufzeit-Integration & UI-Anpassungen.
  - `backend/main.py:25-48` und `root_asgi.py:58-103` dynamisieren: Router aus `system_map.yaml` generieren, FastAPI-Routen per generischem Factory (z. B. `backend/api/bot_router.py`) provisionieren, statt statische `thevoice`/`polaris`-Includes.
  - `backend/api/thevoice/ws_dialog.py:1-210` und `backend/api/polaris/ws_dialog.py:1-180` in wiederverwendbare Basisklasse abstrahieren (gemeinsame Anti-Probe-/Streaming-Logik, Bot-Name, Persona-/io_mode-Konfiguration).
  - Frontend (`server/crownland_site/chat/views.py:1-40`, `home.html`, `home.js`) so umbauen, dass verfügbare Bots/Personas aus Backend-Metadaten (z. B. neuer Endpoint `/api/bots/meta`) geladen und Launch-Buttons dynamisch gerendert werden; Polaris-Gate (`POLARIS_ACCESS_GROUP`) generalisieren.
  - `scripts/ops/preflight.sh:1-132` erweitern, damit neue Bots ohne Codeänderung validiert werden (Hash-Check, Vectorstore, `.status == ready`, optionale Fallback-/Preload-Dateien).
- [ ] Tests & Governance-Updates.
  - Automatisierte Szenarien in `tests/auto/` ergänzen: Admin-Wizard -> Dateiablage -> Preflight -> WebSocket Smoke-Test (`tests/manual/ws_batch_questions.py`) für neuen Bot.
  - Governance-Verweise (`docs/governance/CAB_1.2_EN.txt`, `Crownbot-Behaviour_1.2_EN.txt`, `crownland-ethics-core_EN.txt`) mit Hinweis versehen, wie neue Bots die Anti-Austrix-Regeln (`bots/<slug>/prompts/*anti_austrix*.yaml`) einbetten müssen.
  - README + TODO aktualisieren, damit Prozess (Blueprint, Admin, Preflight, Deployment) dokumentiert ist; Deployment-Checkliste um `sudo systemctl restart crownland@<slug>.service` oder generische Units ergänzen.

##TODO Jan:


Bie Web Research, in 2 Prozesse aufsplitten: Webresearch wird in sepererater Anfrage geregelt, bei der nächsten Anwort wird dann das Research-Ergebniss ind en Dialog eingefügt, somait kann mand ie Recherche Wartezeit überbrücken evetnuell mit Function Caling o. Ä?


## Paket J – Tests Meike und Till
