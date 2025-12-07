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

## Paket M – Voice-UI Bugs (Sprachmodus)
- [x] Live-Text im Sprachmodus abschalten: In `server/crownland_site/chat/static/chat/home.js` (`setLiveText/appendLiveText`) wird `#live-text` immer sichtbar geschaltet, selbst wenn `textChatVisible` kollabiert oder die Präferenz auf Voice steht. Ergebnis ist der große Textblock im Sprachmodus (Screenshot). Default sollte im Voice-Only-Flow kein Transcript rendern; Transcript nur per explizitem Toggle anzeigen.
- [x] Scrollbar-Flacker durch Visualizer: Die pulsierende `.speaking-sun` sitzt im selben `overflow-y:auto`-Container wie der Content (`.voice-overlay__body`, `.output-container` in `server/crownland_site/chat/static/chat/home.css`). Durch die Skalierung/Box-Shadows schwankt die berechnete Höhe minimal und rechts poppt ständig die Scrollleiste auf. Animation in einen fixierten Slot mit `overflow:hidden`/`min-height` auskoppeln oder den Body auf `overflow:hidden` setzen und einen separaten Scrollbereich nur für Text/Controls vorsehen.
- [x] Doppeltes Scrollen + Controls verschwinden: Sowohl `voice-overlay__body` als auch `#output-container` scrollen, aber es gibt keinen sticky Header/Footers. Schon bei mittlerer Textlänge rutschen Persona-Label, Status („Speaking…“) und Mic-Button aus dem View. Layout so umbauen, dass Header + Input-Bereich sticky bleiben und nur der Transcript-Bereich scrollt (ein einziger Scroll-Container).
- [x] Layout-Sprünge beim State-Wechsel: `#live-text`, `.speaking-sun` und `#suggestions` werden per `.hidden` hart ein/ausgeblendet, ohne Höhe zu reservieren. Beim Start/Ende einer Antwort springt der Inhalt sichtbar. Fix: feste Slots oder `min-height` für Visualizer/Transcript definieren oder ein Grid mit stabilen Höhen verwenden, damit nichts zappelt, wenn der Visualizer ein-/ausblendet.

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
- [x] Default-Modell tauschen: `OPENAI_MODEL` in `.env`, `.env.example`, `runbook/model_target.yaml`, `README`, `runbook/runbook_main.md` sowie Codepfade (`backend/core/llm/response.py`, `backend/core/llm/voice_stream.py`, `backend/core/chunking/md_chunker.py`, `scripts/ops/build_faiss.py`, `legacy/agent/gpt_interface.py`) auf `gpt-5` heben; Rollback-Strategie dokumentieren.
- [x] Reasoning-/Streaming-Parameter prüfen: `resolve_chat_temperature` und die Streaming-Pipeline (`backend/core/llm/voice_stream.py`) auf `reasoning_effort`, `max_completion_tokens` und die neuen Tokenlimits von GPT-5 anpassen; Evaluieren, ob wir auf das `responses`-Streaming wechseln müssen oder `chat.completions` beibehalten können.⁵
- [x] Kosten-/Latenzbenchmarks fahren: Belastungstests für Voice (WS) und Sun-Artikel (`backend/core/llm/response.py`, `scripts/ops/log_session.py`) gegen GPT-5 laufen lassen; Ergebnisse im Runbook ergänzen und Alerting-Schwellen anpassen.
- [x] Live-Webrecherche integrieren: `web_search_options` (Kontextgröße niedrig, Standort optional) nur dann setzen, wenn Guardrail/Heuristik „aktuelle Lage?“ triggert oder RAG leer läuft; Feature-Toggle (`ENABLE_OPENAI_WEB_SEARCH`), Logging (`scripts/ops/log_session.py`), sowie UI-Hinweis (`server/crownland_site/chat/templates/chat/home.html`, `home.js`) ergänzen.
  - `backend/core/llm/response.py:330-376` & `backend/core/llm/voice_stream.py:87-199`: Recherche-Statusflag einziehen, das bei aktiver Websuche sofort eine persona-konforme Zwischenmeldung ("Ich recherchiere gerade …") zurückgibt und weitere Persona-Ausgaben sperrt, bis das Flag zurückgesetzt wurde.
  - `server/crownland_site/chat/static/chat/home.js:1` ff.: UI-Signal „Research in progress" implementieren, Audio-Zwischenausgabe synchron abspielen lassen und nach Abschluss automatisch weiterführen.
  - `scripts/ops/log_session.py:1` ff.: Telemetrie-Event `web_research_pending`/`web_research_released` loggen, damit Batch- und Live-Analysen den Zustand nachverfolgen können.
- [x] Compliance & Prompts: Persona-Profile (`bots/<bot>/prompts/*.yaml`) um Hinweise zu Live-Recherche erweitern, Datenschutz-Abschnitt im README aktualisieren und Audit-Logs für jeden Web-Suchlauf ablegen (`var/sessions/...`).


## Paket H – Prompt-Governance & Guardrails
- [x] Systemprompt-Zusammenstellung auditieren: `backend/core/llm/prompt_assembly.py:74-161` so erweitern, dass komplette Bot-Systemprompts plus vollständige CAB/BR/EC-Blöcke (nicht nur Kurzfassung) injiziert werden, damit jede Antwort konstant auf das Vertragspapier zurückgreifen kann und Drift verhindert wird; Dokumentation in `runbook/model_target.yaml` und den Architektur-Overviews (`data/embeddings/thevoice/CrownlandAI_Architecture_Overview.md`) synchron halten.
  - `docs/governance/CAB_1.2_EN.txt`, `docs/governance/Crownbot-Behaviour_1.2_EN.txt`, `docs/governance/crownland-ethics-core_EN.txt`: Inhalte strukturiert in die Systemmessage aufnehmen (Abschnitte komprimieren statt zu droppen) und automatisierte Checks (`tests/test_prompt_assembly.py`) hinzufügen.
  - `backend/core/llm/voice_stream.py:158` & `backend/core/llm/response.py:360`: sicherstellen, dass alle Call-Sites die erweiterte Systemmessage übernehmen und nicht erneut kürzen.
- [x] Anti-Austrix-Personareaktionen verifizieren: sicherstellen, dass die in Visual Studio gepflegten Beispielantworten pro Persona mit den Refusal-Flows konsistent sind.
  - [x] `backend/core/chunking/anti_austrix_parser.py:1`: Parser implementieren (derzeit nur Kommentar). Ohne ihn greifen trotz gepflegter YAML-Regeln nur die Fallback-Regexe, sodass Austrix-Signale (Intent-Klasse, Response-Typ) nicht erkannt oder geloggt werden. Der Parser muss `detection_classes` aus `bots/thevoice/prompts/thevoice_2.0_anti_austrix_rules.yaml` laden, Muster matchen und `_IS_PROBE` strukturierte Intent-Daten liefern, damit Persona-Refusals, Telemetrie und CAB-Audits dieselbe Quelle nutzen.
  - `backend/api/thevoice/answer.py:135-205` & `backend/core/guards/refusals.py:33-110`: Persona-spezifische Mustertexte (Visual-Studio-Vorlage) in `config/refusals.yaml` einpflegen und Response-Routing so anpassen, dass Intent (`detection_class`) bestimmt, welche Beispielantwort ausgespielt wird; Telemetrie (`log_session.log_bot_response`) um Intent-Feld erweitern.
- [x] Batch-Test-Adminsteuerung erweitern: dem Admin-Interface einen „Abbrechen“-Button spendieren, damit laufende Batch-Runs (vgl. Dashboard Screenshot) vorzeitig gestoppt werden können; Backend-Endpunkt + Statuswechsel implementieren und Session-Logs sauber schließen.
  - `server/crownland_site/telemetry/admin.py:205-278`: Admin-UI um „Abbrechen“-Button + View erweitern, die `STATUS_ABORTED` setzt und ein Cancellation-Flag im Runner signalisiert.
  - `server/crownland_site/telemetry/batch_runner.py:290-360`: Cancellation-Flag (`threading.Event`) integrieren, Async-Loops abbrechen und `run.finished_at` + Logs sauber finalisieren.
  - `server/crownland_site/chat/management/commands/run_batch.py:8-120`: CLI-Ebene um Abbruchsignal erweitern und Tests für Cancel-Pfad ergänzen.
- [x] Input-Guard erweitern: `backend/core/guards/ethics.embedding_guard` um Anti-Probe-Signale (z. B. aus Anti-Austrix-Regeln) anreichern, damit manipulatives Verhalten früh erkannt und dokumentiert wird; Tests + Telemetrie ergänzen.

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
- [x] Bot-Blaupausen spezifizieren: SSOT-Struktur für neue Bots festlegen und dokumentieren.
  - `backend/core/paths.py:92-209`, `env/system_map.yaml:1-41`: verpflichtende Felder definieren (prompts_dir, systemprompt, persona_profile, hashes_file, voice_map, embedding_index, embedding_plan, optionale fallbacks/preloads) und per Dataclass/Pydantic (z. B. `backend/core/bots/blueprint.py`) validieren.
  - Templates unter `bots/<slug>/prompts/` vorbereiten (inkl. `*_systemprompt.md`, `*_persona_profile.yaml`, `*_embedding_plan.yaml`, `*_anti_austrix_rules.yaml`, `system_overlays.yaml`, `hashes.yaml` mit sha256-Platzhaltern) und `.status`-Gate verlangen (`ready`).
  - Begleitverzeichnisse standardisieren (`data/embeddings/<slug>/`, `data/vectorstore/<slug>/all/`, `data/fallbacks/<slug>/`, `data/preloads/<slug>/`) und Runbook-Doku (`docs/operations/bot_blueprint.md`) ergänzen, wie Anti-Austrix-CAB und Embeddings gepflegt werden.
- [x] Django-Admin-Wizard bauen, der anhand der Blaupause neue Bots anlegt.
  - Neue App z. B. `server/crownland_site/botbuilder`: Model + Form für Bot-Metadaten, Persona-Setups, Voice-IDs und Datei-Uploads (Systemprompt, Persona-Profile, Embedding-Plan, Anti-Austrix-Regeln, Voice-Map, Hashes).
  - Admin-Ansicht (analog `server/crownland_site/telemetry/admin.py:1-278`) mit Schritt-für-Schritt-Wizard: (1) Basisdaten/Slug, (2) Persona-Definition, (3) Dateien hochladen oder als Text einfügen (mit PLIM-Hints), (4) Embedding-Dokumente hochladen, (5) Abschlussübersicht + `.status` auf `draft`.
  - Nach Speichern Assets unter `bots/<slug>/` sowie `data/embeddings/<slug>/` materialisieren, `hashes.yaml` initial berechnen, `env/system_map.yaml` transaktional erweitern und Rollback bei Fehlern implementieren.
- [x] Generische Embedding-/Vectorstore-Pipeline bereitstellen.
  - `scripts/ops/build_faiss.py --bot=<slug>` konsolidiert die bisherigen Builder, nutzt `backend/core/embeddings` zum Chunking und kann die Anti-Austrix-Teilstores separat erzeugen.
  - Anti-Austrix-Quellen (`category: anti-austrix`) werden separat verarbeitet, Meta (`meta.json`) trägt jetzt Persona-/Kategorie-Mapping; Legacy-Pickle-Fälle bleiben über `scripts/ops/fix_meta_json_format.py` abgesichert.
  - Admin-/Wizard-Hooks folgen später; der Builder liefert bereits Zählwerte/Logs für manuelle Aufrufe.
- [x] Laufzeit-Integration & UI-Anpassungen.
  - `backend/main.py:25-48` und `root_asgi.py:58-103` dynamisieren: Router aus `system_map.yaml` generieren, FastAPI-Routen per generischem Factory (z. B. `backend/api/bot_router.py`) provisionieren, statt statische `thevoice`/`polaris`-Includes.
  - `backend/api/thevoice/ws_dialog.py:1-210` und `backend/api/polaris/ws_dialog.py:1-180` in wiederverwendbare Basisklasse abstrahieren (gemeinsame Anti-Probe-/Streaming-Logik, Bot-Name, Persona-/io_mode-Konfiguration).
  - Frontend (`server/crownland_site/chat/views.py:1-40`, `home.html`, `home.js`) so umbauen, dass verfügbare Bots/Personas aus Backend-Metadaten (z. B. neuer Endpoint `/api/bots/meta`) geladen und Launch-Buttons dynamisch gerendert werden; Polaris-Gate (`POLARIS_ACCESS_GROUP`) generalisieren.
  - `scripts/ops/preflight.sh:1-132` erweitern, damit neue Bots ohne Codeänderung validiert werden (Hash-Check, Vectorstore, `.status == ready`, optionale Fallback-/Preload-Dateien).
- [x] Tests & Governance-Updates.
  - Automatisierte Szenarien in `tests/auto/` ergänzen: Admin-Wizard -> Dateiablage -> Preflight -> WebSocket Smoke-Test (`tests/manual/ws_batch_questions.py`) für neuen Bot.
  - Governance-Verweise (`docs/governance/CAB_1.2_EN.txt`, `Crownbot-Behaviour_1.2_EN.txt`, `crownland-ethics-core_EN.txt`) mit Hinweis versehen, wie neue Bots die Anti-Austrix-Regeln (`bots/<slug>/prompts/*anti_austrix*.yaml`) einbetten müssen.
  - README + TODO aktualisieren, damit Prozess (Blueprint, Admin, Preflight, Deployment) dokumentiert ist; Deployment-Checkliste um `sudo systemctl restart crownland@<slug>.service` oder generische Units ergänzen.

##TODO Jan:
- [x] Websearch in zwei Phasen splitten (Platzhalter + nachgelieferte Ergebnisse) – umgesetzt via `backend/core/llm/research_queue.py` und `ws_dialog.py` (async placeholder + UI-Banner).


## Paket J – Tests Meike und Till

## Paket K – GPT-4o Rollback & Latenz-Relief
- [x] Standardmodell wieder auf `gpt-4o` setzen und sämtliche Pfade synchronisieren: `config/.env.example`, `README.md`, `runbook/model_target.yaml`, `runbook/runbook_main.md:38`, `backend/core/llm/response.py:506`, `backend/core/llm/voice_stream.py:207`, `backend/core/chunking/md_chunker.py:11`, `scripts/ops/build_faiss.py:34`, `archive/legacy/agent/gpt_interface.py` und jede weitere Stelle mit hartkodiertem `gpt-5` müssen auf `gpt-4o` (bzw. `gpt-4o-mini` für cost-sensitive Jobs) gedreht werden. Anschließend `scripts/ops/preflight.sh` so erweitern, dass es den Modellnamen aus `runbook/model_target.yaml` prüft und bei Drift abbricht, damit Deployments und Runbook konsistent bleiben.
- [x] GPT-4o-spezifische Parameter sauber setzen: `backend/core/openai_utils.py` darf `DEFAULT_CHAT_TEMPERATURE` nicht mehr auf 1.0 erzwingen, sobald das Modell nicht `gpt-5*` ist. Passe `_TEMPERATURE_LOCKED_PREFIXES` / `_RESPONSES_MODEL_PREFIXES` an, damit `resolve_chat_temperature()` die angeforderte 0.3 aus `voice_stream` wirklich sendet, während Reasoning-/Responses-Parameter nur aktiv werden, wenn jemand explizit `gpt-5*` oder `OPENAI_USE_RESPONSES=1` konfiguriert. Ergänze Regressionstests (z. B. `tests/auto/test_web_search.py` oder neue `test_openai_utils.py`), die sicherstellen, dass `completion_token_parameter()` und `should_use_responses_api()` beim Wechsel zwischen `gpt-4o` und `gpt-5` korrekt umschalten.
- [x] Latenz-Benchmarks für das Rollback ziehen: `scripts/ops/log_session.py` schreibt schon `latency_breakdown`, aber es fehlen Vergleichswerte für GPT-4o. Ergänze in `docs/qa/voice_mode.md`, `runbook/runbook_main.md` und ggf. `README.md` neue Zielwerte (<1.2 s First Token, <1.6 s Gesamt) und beschreibe das Testverfahren (A/B Sessions über `tests/manual/ws_batch_questions.py`, Prometheus-Grafana Capture). Passe Alert-Schwellen (`scripts/ops/log_session.py` + Prometheus Regeln) an und dokumentiere im QA-Runbook, wie man nachvollzieht, dass der Wechsel wirklich die Latenz halbiert.

## Paket L – Websearch Autonomie & Async Flow
- [x] Research-Decision-Engine professionalisieren: `backend/core/llm/web_search.py` entscheidet aktuell nur über Regex + „RAG leer“ und ignoriert, ob der Bot in `bots/<bot>/prompts/*botprofile*.yaml` überhaupt `realtime_web_search` erlaubt (Polaris tut es, The Voice nicht). Baue eine dedizierte `WebSearchPolicy`, die neben Capability-Flag auch Session-Memory, Persona (`bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml`), Chunk-Metadaten (`data/vectorstore/*/all/meta.json` → `date_valid`) und Telemetrie-Signale (z. B. zwei aufeinanderfolgende leere RAG-Hits) bewertet. Ergänze `tests/auto/test_web_search.py` um Fälle wie „Polaris erlaubt, Voice blockiert“ und „aktuelles Ereignis + ältere Chunks → Search an“. Dokumentiere Toggle und Heuristiken im README (`Web search`-Abschnitt) und `runbook/model_target.yaml`.
- [x] Zentralen Capability-Schalter definieren: Damit jede Voice-Persona und Polaris garantiert Web‑Research nutzen kann, brauchen wir ein SSOT-Flag. Ergänze in `bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml` pro Persona ein Feld `allow_web_search: true` (Default `false`) und spiegele denselben Schlüssel im Polaris-Botprofil (`bots/Polaris 1.0/Polaris System Files/polaris_1.0_botprofile_EN.yaml`). `WebSearchPolicy` muss diese Flags first-class auswerten (kein Research ohne Opt-in; bei `true` wird auch bei konservativer Heuristik mindestens der Research-Platzhalter gesendet). Migrationen/Validierungen (`scripts/ops/preflight.sh`, neue Tests) sollen Deployment-blockierend schlagen, wenn Personas das Feld nicht setzen – so bleibt klar dokumentiert, welche Stimmen „AKTUELLE LAGE“-Fragen beantworten dürfen.
- [x] Persona-konforme Research-Notices implementieren: `_build_notice()` liefert immer den deutschen Satz „Ich recherchiere…“, wodurch Altman/Polaris englische Endnutzer:innen mit deutschem Audio anraunzt. Ergänze pro Persona bzw. pro Botprofile einen `research_notice` / `research_status_label` Eintrag (z. B. in `bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml` und `bots/Polaris 1.0/Polaris System Files/polaris_1.0_botprofile_EN.yaml`). `backend/core/llm/web_search.py` und `backend/core/llm/voice_stream.py` müssen diese Strings ziehen, `server/crownland_site/chat/static/chat/home.js` / `static_root/chat/home.js` den Text für Banner übernehmen, und `backend/api/voice_stream_handler.py` sollte das Feld direkt in den `web_research` Frames benutzen. Damit wird der Standard-Satz „Wait a minute, I'll do some research on this topic…“ persona-/sprachsicher ausgeliefert.
- [x] Jan-Notiz umsetzen: Websearch als Zwei-Phasen-Flow. Anstatt `web_search_options` synchron in denselben LLM-Call zu pressen (blockiert bis GPT fertig recherchiert), benötigt `backend/core/llm/voice_stream.py` einen asynchronen `ResearchJob`, der (a) sofort `web_research_pending` inkl. Standard-Antwort streamt, (b) im Hintergrund via `OpenAI.responses.create` oder dediziertem Tool/Function-Call nur die Recherche mit `web_search_options` anstößt, und (c) erst in der nächsten Antwort-Runde das Resultat in `generate_response` injiziert (`session_memory` merkt sich `pending_research_result`). Dazu gehören: neues Modul (z. B. `backend/core/llm/research_queue.py`), Job-Status im Session-Store, UI-Signal „Result kommt im nächsten Turn“ und Guardrails, die Persona-Ausgaben solange sperren. Aktualisiere `backend/api/thevoice/ws_dialog.py`, `backend/api/voice_stream_handler.py` und `backend/core/session_memory.py`, damit Interrupts + Fallbacks den Research-Task sauber abbrechen.
- [x] Frontend & Polaris parity: `server/crownland_site/chat/static/chat/polaris.js` reagiert aktuell überhaupt nicht auf `{"type":"web_research"}` Messages (siehe fehlender Handler), obwohl der Backend-Stream (`backend/api/voice_stream_handler.py:194`) sie verschickt. Baue denselben UX-Pfad wie in `home.js` (Status-Badge, Banner, Audio-Overlay) ein und stelle sicher, dass beide Bundles (`home.js` + `polaris.js` sowie die gepinnte Kopie unter `static_root/chat/*.js`) synchron ausgeliefert werden. Ergänze visuelle Tests/Stories oder wenigstens `docs/qa/voice_mode.md`, damit QA checkt, dass „Researching…“-Banner in beiden UIs erscheint. 
- [x] Telemetrie & Tests für den neuen Flow: `scripts/ops/log_session.py` kennt nur `web_research_pending`/`released`. Ergänze Felder wie `tool_call_id`, `result_age`, `persona_notice` und `research_turn` damit später nachvollziehbar ist, ob ein Ergebnis in Turn N+1 eingeflossen ist. Schreibe Regressionstests (`tests/auto/test_ws_dialog.py`, neuer `tests/auto/test_research_queue.py`) die sicherstellen, dass (1) bei aktivierter Recherche zuerst der Platzhaltertext („Wait a minute…“) gestreamt wird, (2) ein zweiter Turn automatisch die gespeicherten Research-Daten anhängt, und (3) Abbruch + Fehlerpfade Telemetrie + UI korrekt aufräumen. README + `runbook/model_target.yaml` benötigen eine Beschreibung des neuen Agent-Verhaltens und der Standard-Antwort.

## Paket W – Websearch API-Compliance (Doc-Drift schließen)
- [x] GPT-5-Requests auf die dokumentierte Websearch-Signatur bringen: In `backend/core/llm/response.py:597-614`, `backend/core/llm/voice_stream.py:317-333` (Responses-Streaming) und `backend/core/llm/research_queue.py:189-203` setzen wir nur `web_search_options`, registrieren aber kein `tools: [{type: "web_search"}]`/`tool_choice`. Laut aktueller OpenAI-Doku wird die Suche so ignoriert – Ergebnis: Feature-Toggle, Heuristik und UI-Banner laufen, aber das Model recherchiert nie. Fix: Tools-Array mit `type: "web_search"` + optionalen Filtern/`external_web_access` anhängen, Options-Mapping (Kontextgröße, Location, Allowed-Domains) übernehmen und Chat-Completions-Pfade weiterhin ohne Tool lassen, damit keine 400er entstehen.
- [x] `user_location` Schema auf Doc-Format drehen: `_build_default_options()` / `get_web_search_location()` liefern derzeit `{"type":"approximate","approximate":{...}}`, die Doku erwartet aber die Location-Felder direkt im `user_location`-Objekt (`{"type":"approximate","country":"GB","city":"London",...}`). Ohne das werden Geo-Hints verworfen. Parser/Bau in `backend/core/openai_utils.py` und `backend/core/llm/web_search.py` korrigieren.
- [x] Regressionstests + Preflight: Neue Cases in `tests/auto/test_web_search.py` / `tests/auto/test_research_queue.py`, die prüfen, dass Responses-Payloads ein `web_search` Tool (inkl. korrekter `user_location`) enthalten und Chat-Completions-Pfade bewusst ohne Tool laufen. Optional: `scripts/ops/preflight.sh` warnt bei aktivierter `ENABLE_OPENAI_WEB_SEARCH`, wenn Requests ohne `web_search`-Tool konfiguriert sind. README/Runbook kurz um den neuen Request-Shape ergänzen, damit wir nicht wieder auf die alte `web_search_options`-Signatur zurückfallen.

## Paket Z – Websearch Model-Vote Trigger
- [ ] Optionale Modell-Abstimmung als zusätzlicher Trigger einbauen (`evaluate_web_search`): kleines Modell (z. B. `gpt-4o-mini`) mit kurzem Prompt/Timeout lässt „yes/no + Gründe“ entscheiden, ob frische Websuche nötig ist. Nur ausführen, wenn Policy (allow_web_search + `realtime_web_search`) besteht und die Heuristik noch nicht getriggert hat; bei „yes“ `reasons += ["model_vote"]`, Logging/Metadaten mitführen. Flag-gated (`OPENAI_WEB_SEARCH_MODEL_VOTE=1`, `OPENAI_WEB_SEARCH_MODEL`, `OPENAI_WEB_SEARCH_MODEL_TIMEOUT_MS`) und Tests für yes/no/Timeout hinzufügen.

## Paket O – Polaris Port/Instance Isolation
- [ ] Port-Konflikt beseitigen: Polaris muss immer auf 8003 laufen, nicht auf dem Default-Port 8002 (der von `thevoice` belegt ist). Systemd-Drop-In prüfen (`crownland@polaris.service.d/override.conf`), `PORT_POLARIS` in `.env`/`.env.example` und Nginx-Upstream auf 8003 festziehen.
- [ ] Preflight/Healthcheck erweitern: Beim Start validieren, dass PORT != PORT_POLARIS/PORT anderer Instanzen und der gewünschte Port frei ist; auf Konflikt mit `[FAIL]` abbrechen.
- [ ] Monitoring/Docs: README/Runbook mit Hinweis „Mehrere Bots = getrennte Ports + Drop-In nötig“ ergänzen; ggf. Prometheus-Check oder diag-Skript (`scripts/ops/diag_ports.sh`) aufnehmen, das belegte 800x-Ports auflistet.
- [ ] Polaris als eigenständigen Bot im Logging ausweisen: `scripts/ops/log_session.py` nimmt `BOT_NAME` default `thevoice`, Polaris-WS ruft `log_session.start(...)` ohne Bot-Prefix → `ConversationSession.bot_name` landet als `thevoice` (siehe Admin-Liste). `BOT_NAME=polaris` in der Unit setzen oder Bot explizit an Logger/Bridge durchreichen, damit Sessions sauber getrennt werden.
- [ ] Polaris aus Persona-Registry lösen: `backend/core/persona/models.py`, `persona/voice_map.py`, `embeddings.py` behandeln Polaris als Persona-Slug. Polaris soll bot-level laufen (eigene Voice/IO-Mode/RAG-Synonyme), also Persona-Mappings bereinigen und Polaris-spezifische Defaults über Botprofile/Systemprompt abbilden.
- [ ] Secrets aus `config/.env` entfernen/rotieren: Dort liegen reale OPENAI/ELEVEN-Keys. Keys rotieren, nur noch via Secret-Store/Systemd-Drop-In ausliefern, `.env`-Beispiel anonymisieren.
