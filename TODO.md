# TODO-Plan – Voice-Mode, Whisper & Repo-Aufräumarbeiten

## Paket A – OpenAI Whisper fest verankern
- [x] Prüfen, dass der bestehende `OPENAI_API_KEY` Audio-Endpunkte nutzen darf und im Deployment-Secret hinterlegt ist (`config/.env`, `config/.env.example`).¹
- [x] Limits & Kosten festhalten (`whisper-1`: $0.006/Minute, 25 MB Upload-Limit, unterstützte Formate WAV/MP3/MP4/M4A/FLAC) und im Runbook dokumentieren (`runbook/model_target.yaml`).²
- [x] Datenschutz-/Auftragsverarbeitung prüfen: Logging-Opt-out setzen (`x-oa-data-collection-opt-out: true`), Löschfristen definieren, Privacy-Abschnitt im README ergänzen (`README.md`).
- [x] Konfigurierbare Defaults einführen (`OPENAI_WHISPER_MODEL`, `WHISPER_CHUNK_SECONDS`, `WHISPER_TIMEOUT_S`) inkl. `.env.example` und Settings-Layer in `backend/core/openai_utils.py`.
- [x] Whisper-Sprache hart auf Englisch konfigurieren (`OPENAI_WHISPER_LANGUAGE`, `backend/core/asr/openai_whisper.py`).

## Paket B – Backend-Integration & Streaming-Fluss
- [x] Abstrakte ASR-Fassade in `backend/core` aufsetzen (z. B. `core/asr/__init__.py`), Whisper-Client als primäre Implementierung hinterlegen, bisherigen Stub durch `backend/core/asr/stub.py` ablösen.³
- [x] Request-Pipeline anpassen: Audio-Uploads in `backend/api/thevoice/ws_dialog.py` Stückeln, Whisper via `POST /v1/audio/transcriptions` ansprechen, Zwischenstände zurück in `backend/core/response.py`.
- [x] Error-Handling & Monitoring ergänzen: Retries bei 429, Kosten- und Latenzmetriken publizieren (`scripts/ops/log_session.py`, Prometheus-Hooks), Fallback auf lokale CPU-Whisper vorbereiten.
- [x] Whisper-Client säubern: `response_format="text"` verursacht JSONDecode-Warnungen im OpenAI-SDK; dedizierte Response-Behandlung oder Logging-Filter implementieren.
- [x] Prometheus-Integration produktiv machen: `/metrics` Endpunkt absichern, Scrape-Config für Deployment definieren, grundlegende Alerts (Latency/Errors) aufsetzen.
- [ ] End-to-End-Tests (Streaming/Burst/Longform) in `tests/test_ws*.py` erweitern, Mock-Recorder für Whisper einführen.

## Paket C – Gesprächsmodus & UI-Verhalten
- [x] Onboarding-Schritte im Start-Overlay ausblenden, solange die Begrüßungsanimation läuft (`home.js`), damit nichts in die Animation rutscht.
- [x] Silence-Detection im Browser dynamisch kalibrieren (`home.js`) – RMS-basierte Schwelle mit Noise-Floor & Mindestaufnahmedauer.
- [x] Nutzerfluss finalisieren (`server/crownland_site/chat/templates/chat/home.html` & `home.js`): Auto-Mikrofonstart nach Consent, Interrupt-Regeln, dezenter Textchat-Button als Fallback.
- [x] Voice-Animation verfeinern (`home.css`/`home.js`): Grauer „Denkt“-Ring mit langsamer Rotation, sofortiges Triggern bei ElevenLabs-Streaming.
- [x] Privacy-Messaging im UI platzieren (`server/crownland_site/chat/templates/chat/base.html`), Hinweis auf Audio-Verarbeitung durch OpenAI.
- [x] QA-Plan festzurren: Latenzbenchmarks, Paketverlust-Simulation, Kosten-Drift, dokumentiert im neuen QA-Runbook (`docs/qa/voice_mode.md`).
- [ ] Live-Chat als Defaultfluss ausrollen (`server/crownland_site/chat/static/chat/home.js`, `home.html`, `home.css`):
  - Overlay direkt in den laufenden Voice-Modus führen (Persona-Auswahl optional, Start-Button/Onboarding überspringen, Animation ab Bildschirmöffnung aktiv).
  - Persistente Mikrofonfreigabe nutzen (`VOICE_PREF_KEY`); nur einmalig nach Consent fragen und anschliessend automatisch mit Aufnahme starten.
  - Kontinuierliches Hören/Antworten: Animation behält Voice-Visualizer, wechselt zwischen „hört zu“ und „spricht“, TTS-Interrupt bleibt möglich, Aufnahme soll nach Bot-Antwort sofort weiterlaufen.
  - Text-/Button-UI als Fallback verfügbar halten (z. B. einklappbarer Bereich), ohne den Live-Flow zu unterbrechen.
  - Sicherstellen, dass User jederzeit unterbrechen kann (manuelles Stopp-Signal sendet `interrupt`, UI spiegelt Status), Logging/Consent-Events weitergeführt werden.

## Paket D – Repository-Hygiene & Struktur
- [x] Laufzeit-Artefakte bündeln: `batch_results*`, `diag_*`, Logs, Tempfiles, `static_root/` und Session-JSONLs sind jetzt unter `var/` einsortiert; Pfade in Skripten/Tests angepasst und `.gitignore` aktualisiert.
- [x] SQLite-Datei aus Repo entfernen (`server/crownland_site/db.sqlite3`), Persistenz nur via `var/db/` oder Docker-Volume.
- [ ] Legacy-Code separieren: `legacy/` und doppelte Backend-/Frontend-Strukturen archivieren oder in Subrepo auslagern; Deploy-Skripte aktualisieren, damit nur aktueller Stack verwendet wird.
- [x] Dokumente harmonisieren: Governance-Dokumente nach `docs/governance/`, Arbeitsabläufe nach `docs/operations/` verschoben und README-Dokumentationskarte ergänzt.
- [x] Virtuelle Umgebung & lokale Tooling-Dateien prüfen (`venv/`, `env/`, `__pycache__/`), `.gitignore` um `.pytest_cache/` und ähnliche Artefakte ergänzt.
- [ ] Deployment-Konfigurationen nachziehen: `config/.env` und Secrets im Deployment auf `docs/governance`-Pfade anpassen, hinterlegte Provider-Keys rotieren und nur noch via Secret-Store ausrollen.

## Paket E – Backend-Modularisierung & Packaging
- [ ] `backend/core` in logischere Subpackages gliedern (`core/asr`, `core/tts`, `core/llm`, `core/persona`, `core/guards`), Imports bereinigen, interne APIs dokumentieren.
- [ ] Gemeinsame Modelle/Schemas konsolidieren (`backend/api/thevoice/models.py`, `backend/api/polaris`), FastAPI-Pydantic-Modelle zentralisieren.
- [ ] Packaging modernisieren: `pyproject.toml` (PEP 621) einführen, Abhängigkeiten aus `requirements.txt` übernehmen, Dev/Prod-Extras definieren.
- [ ] `root_asgi.py` + `backend/main.py` in ein `apps/gateway`-Paket überführen, um Django/FastAPI-Einstiege sauber zu kapseln.

## Paket F – Tooling, Tests & Ops
- [x] Skripte ordnen (`scripts/` vs. `legacy/scripts/`): nach Zweck kategorisieren (`scripts/ops`, `scripts/dev`), README im Ordner mit Nutzungshinweisen (`scripts/README.md`).
- [x] Tests aufräumen: manuelle WS-Utilities (`tests/ws_*`) in `tests/manual/`, Audio-Files (`tests/tts_test_young.wav`) in `tests/assets/`, automatisierbare Tests in `tests/auto/`.
- [ ] GitHub Actions oder CI-Pipeline ergänzen (Lint, Tests, Smoke), Artefakte nach `var/ci/` schreiben.
- [ ] Dokumentation aktualisieren: Architekturübersicht (`docs/architecture/`), Betriebs-Playbook (`runbook/`), neue Whisper-Integration beschreiben.

## Paket G – GPT-5 & Live-Webrecherche
- [ ] Zugang + SDK-Upgrade klären: sicherstellen, dass das Projekt Zugriff auf `gpt-5` (kein Mini) erhält und `requirements.txt` auf `openai>=2.6.x` angehoben wird (inkl. Pipfile/`pip-compile`, Docker-Images, `scripts/ops/preflight.sh`).⁴
- [ ] Default-Modell tauschen: `OPENAI_MODEL` in `.env`, `.env.example`, `runbook/model_target.yaml`, `README`, `runbook/runbook_main.md` sowie Codepfade (`backend/core/response.py`, `backend/core/voice_stream.py`, `backend/core/chunking/md_chunker.py`, `scripts/ops/build_faiss_thevoice.py`, `legacy/agent/gpt_interface.py`) auf `gpt-5` heben; Rollback-Strategie dokumentieren.
- [ ] Reasoning-/Streaming-Parameter prüfen: `resolve_chat_temperature` und die Streaming-Pipeline (`backend/core/voice_stream.py`) auf `reasoning_effort`, `max_completion_tokens` und die neuen Tokenlimits von GPT-5 anpassen; Evaluieren, ob wir auf das `responses`-Streaming wechseln müssen oder `chat.completions` beibehalten können.⁵
- [ ] Kosten-/Latenzbenchmarks fahren: Belastungstests für Voice (WS) und Sun-Artikel (`backend/core/response.py`, `scripts/ops/log_session.py`) gegen GPT-5 laufen lassen; Ergebnisse im Runbook ergänzen und Alerting-Schwellen anpassen.
- [ ] Live-Webrecherche integrieren: `web_search_options` (Kontextgröße niedrig, Standort optional) nur dann setzen, wenn Guardrail/Heuristik „aktuelle Lage?“ triggert oder RAG leer läuft; Feature-Toggle (`ENABLE_OPENAI_WEB_SEARCH`), Logging (`scripts/ops/log_session.py`), sowie UI-Hinweis (`server/crownland_site/chat/templates/chat/home.html`, `home.js`) ergänzen.
  - `backend/core/response.py:330-376` & `backend/core/voice_stream.py:87-199`: Recherche-Statusflag einziehen, das bei aktiver Websuche sofort eine persona-konforme Zwischenmeldung ("Ich recherchiere gerade …") zurückgibt und weitere Persona-Ausgaben sperrt, bis das Flag zurückgesetzt wurde.
  - `server/crownland_site/chat/static/chat/home.js:1` ff.: UI-Signal „Research in progress" implementieren, Audio-Zwischenausgabe synchron abspielen lassen und nach Abschluss automatisch weiterführen.
  - `scripts/ops/log_session.py:1` ff.: Telemetrie-Event `web_research_pending`/`web_research_released` loggen, damit Batch- und Live-Analysen den Zustand nachverfolgen können.
- [ ] Compliance & Prompts: Persona-Profile (`bots/<bot>/prompts/*.yaml`) um Hinweise zu Live-Recherche erweitern, Datenschutz-Abschnitt im README aktualisieren und Audit-Logs für jeden Web-Suchlauf ablegen (`var/sessions/...`).


## Paket H – Prompt-Governance & Guardrails
- [ ] Systemprompt-Zusammenstellung auditieren: `backend/core/prompt_assembly.py:74-161` so erweitern, dass komplette Bot-Systemprompts plus vollständige CAB/BR/EC-Blöcke (nicht nur Kurzfassung) injiziert werden, damit jede Antwort konstant auf das Vertragspapier zurückgreifen kann und Drift verhindert wird; Dokumentation in `runbook/model_target.yaml` und den Architektur-Overviews (`data/embeddings/thevoice/CrownlandAI_Architecture_Overview.md`) synchron halten.
  - `docs/governance/CAB_1.2_EN.txt`, `docs/governance/Crownbot-Behaviour_1.2_EN.txt`, `docs/governance/crownland-ethics-core_EN.txt`: Inhalte strukturiert in die Systemmessage aufnehmen (Abschnitte komprimieren statt zu droppen) und automatisierte Checks (`tests/test_prompt_assembly.py`) hinzufügen.
  - `backend/core/voice_stream.py:158` & `backend/core/response.py:360`: sicherstellen, dass alle Call-Sites die erweiterte Systemmessage übernehmen und nicht erneut kürzen.
- [ ] Anti-Austrix-Personareaktionen verifizieren: sicherstellen, dass die in Visual Studio gepflegten Beispielantworten pro Persona mit den Refusal-Flows konsistent sind.
  - `backend/core/chunking/anti_austrix_parser.py:1`: Parser implementieren (derzeit nur Kommentar), der `detection_classes` aus `bots/thevoice/prompts/thevoice_2.0_anti_austrix_rules.yaml` lädt und `_IS_PROBE` strukturierte Intent-Daten liefert.
  - `backend/api/thevoice/answer.py:135-205` & `backend/core/refusals.py:33-110`: Persona-spezifische Mustertexte (Visual-Studio-Vorlage) in `config/refusals.yaml` einpflegen und Response-Routing so anpassen, dass Intent (`detection_class`) bestimmt, welche Beispielantwort ausgespielt wird; Telemetrie (`log_session.log_bot_response`) um Intent-Feld erweitern.
- [ ] Batch-Test-Adminsteuerung erweitern: dem Admin-Interface einen „Abbrechen“-Button spendieren, damit laufende Batch-Runs (vgl. Dashboard Screenshot) vorzeitig gestoppt werden können; Backend-Endpunkt + Statuswechsel implementieren und Session-Logs sauber schließen.
  - `server/crownland_site/telemetry/admin.py:205-278`: Admin-UI um „Abbrechen“-Button + View erweitern, die einen neuen Status `cancelled` setzt und ein Cancellation-Flag im Runner signalisiert.
  - `server/crownland_site/telemetry/batch_runner.py:290-360`: Cancellation-Flag (`threading.Event`) integrieren, Async-Loops abbrechen und `run.finished_at` + Logs sauber finalisieren.
  - `server/crownland_site/chat/management/commands/run_batch.py:8-120`: CLI-Ebene um Abbruchsignal erweitern und Tests für Cancel-Pfad ergänzen.

---
¹ https://platform.openai.com/account/api-keys  
² https://platform.openai.com/docs/guides/speech-to-text  
³ Relevant: `backend/core/asr/__init__.py`, `backend/core/asr/openai_whisper.py`, `backend/core/asr/stub.py`, `backend/api/thevoice/ws_dialog.py`, `backend/core/response.py`
⁴ https://github.com/openai/openai-python/blob/master/CHANGELOG.md (GPT-5-Unterstützung ab v2.x)  
⁵ https://app.stainless.com/api/spec/documented/openai/openapi.documented.yml (`ChatModel`/`web_search_options` für GPT-5)
