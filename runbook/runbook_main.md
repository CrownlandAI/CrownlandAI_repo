# CrownlandAI – Multi-Bot Deployment Blueprint  
**Version:** 2025.1  
**Status:** Referenz-Blueprint für alle Bots  
**Gültigkeit:** Alle Bots (persona-gebunden oder neutral)  
**Normative Basis:** CAB, Behaviour, Ethics (read-only, unveränderbar)  

---

## ARCHITEKTURGRUNDLAGEN
- `systemd`-kontrollierte Services pro Bot  
- Ordnerstruktur strikt nach Vorgabe (`/bots/<botname>/`, `/data/embeddings/<botname>/`, `/frontend/<botname>/` …)  
- Keine Autodetektionen, keine Platzhalter, keine Fallbacks außerhalb spezifizierter Module  
- Endpoints immer unter `/api/<botname>/...`  
- io_mode definierbar: `V2V`, `T2V`, `T2T`, `V2T`  

---

## MODULE M1–M10 (System & Infrastruktur)

### M1 – Ordnerstruktur & Artefakte
- Verzeichnisse:
  - `/bots/<botname>/prompts/`
  - `/data/embeddings/<botname>/`
  - `/frontend/<botname>/`
  - `/exports/<botname>/`
  - `/home/ubuntu/CrownlandAI_new/var/sessions/<botname>/`
- Pflichtartefakte:
  - `systemprompt.md`
  - `<botname>_persona-profile.md`
  - `<botname>_botprofile.yaml`
  - `embedding_index.yaml` + mindestens eine ZIP-Datei
- **Testgatter:** Alle Dateien > 5 KB, Existenz-Checks grün → sonst **HOLD**

---

### M2 – Backend-Initialisierung

Das verwendete Modell MUSS dem Wert aus `runbook/model_target.yaml` entsprechen (Standard: `gpt-4o`).

Der Agent vergleicht `OPENAI_MODEL` aus der ENV mit dem Zielmodell in `model_target.yaml`.

Beide Einträge müssen exakt denselben String enthalten.

Abweichung (z. B. `gpt4`, `gpt-4`, `alias-*`) führt zu:  
→ **HOLD – model mismatch**

Upgrade- bzw. Rollback-Strategie (z. B. wenn GPT-5 getestet oder zurückgedreht wird):
- `OPENAI_MODEL` in `config/.env` und Deployment-Secrets auf das Zielmodell setzen (Default: `gpt-4o`).
- `runbook/model_target.yaml` → `expected_model: <zielmodell>` + Kommentar anpassen.
- README Abschnitt „Environment & Configuration“ aktualisieren (Default-Hinweis und ggf. GPT-5-Besonderheiten).
- Preflight erneut ausführen (`scripts/ops/preflight.sh <bot>`), um Modellabweichungen aufzudecken.
- GPT-5-Parameter: `OPENAI_REASONING_EFFORT` (`light|medium|heavy`, Default `medium`) steuert die Responses-Rechenintensität, `OPENAI_MAX_COMPLETION_TOKENS` überschreibt bei Bedarf das Token-Limit (Defaults: 4096 für GPT-5, 800 für ChatCompletions). Nur setzen, wenn Responses bewusst genutzt werden sollen.

Bei GPT-Ausfall (Timeout, Fehler, Leerantwort):

- Ausgabe wird ersetzt durch Fallbacktext aus `fallback_template.md`
- GPT-Ausgabe wird markiert: `"ok": false`, `"text": "System unavailable"`
- Logging-Eintrag: `"event": "gpt_failure"`

API: `/api/<botname>/`  
ASGI-Entry: `apps.gateway.fastapi:app`  
Gateway-Bündler (Django + FastAPI): `apps.gateway.asgi:app`  
Healthcheck: `/api/<botname>/health` → `{"status":"ok"}`  

**Testgatter:** `curl` liefert 200 + JSON → sonst **HOLD**

---

### M3 – WebSocket-Handler
- Endpoint: `/api/<botname>/stream`
- Muss Handshake bestätigen (`<botname>/ws:ok`)  
- Verarbeitet Audio-Streams, TTS-Ausgabe, Interrupt-Signale  
- **Testgatter:** WS-Verbindung stabil → sonst **HOLD**

---

### M4 – Persona-Routing
- Endpoint: `POST /api/<botname>/persona`  
- Persona wird via `VOICE_<PERSONA>` (ENV) aufgelöst  
- Fehler → strukturierte Refusal  
- **Testgatter:** Persona → Voice-ID korrekt → sonst **HOLD**

---

### M5 – Interrupt
- Endpoint: `POST /api/<botname>/interrupt`  
- Setzt `STATE.interrupted = true`  
- Bricht laufende TTS-Ausgabe ab  
- **Testgatter:** Response `{"stopped": true, "cleared": true}` → sonst **HOLD**

---

### M6 – Embedding-Bindung
- Bindung: `embedding_index.yaml` + ZIP-Bundle pro Persona  
- Endpoint: `GET /api/<botname>/state` → `{"embeddings":{"bound":true}}`  
- **Testgatter:** Embeddings geladen → sonst **HOLD**

---

### M7 – Policy Hooks
- CAB + Behaviour + Ethics werden vor jeder Ausgabe geladen  
- Bei Fehlern → **HOLD – missing CAB**  
- Hook: `guard_output(text)`  
- **Testgatter:** Policies geladen → sonst **HOLD**

---

### M8 – Frontend-Ausgabe
- Statische Seite `/frontend/<botname>/index.html`  
- Muss unterstützen:
  - Persona-Set
  - Interrupt
  - Push-to-Talk  
- **Testgatter:** Dateien vorhanden, per HTTP abrufbar → sonst **HOLD**

---

### M9 – Systemstart
- systemd-Unit: `crownland@<botname>.service`  
- Startvorbereitung: `.status = ready`  
- Start: `systemctl start crownland@<botname>`  
- Verifikation: `python3 scripts/verify_bot.py <botname>`  
- **Testgatter:** Service läuft, Health/WS-Check grün → sonst **HOLD**

---

### M10 – Session Logging

- Bei Logging-Fehler (z. B. Schreibrechte, I/O-Ausfall):
  - Temporäre Datei `log_fallback_<timestamp>.jsonl` wird im Projektroot oder RAM angelegt
  - Logging-Eintrag: `"event": "logging_failure"`, `"recovered": true`
- Sobald wieder schreibbar: automatisierte Synchronisation der Fallback-Logs
- Im Validierungsmodus (`--mode validate`) wird ein Audit-Report erstellt:
  - Format: `audit/validation_report.yaml`
  - Inhalt:
    - `task_id`
    - `status` (OK, WARN, ERROR)
    - `details[]`
    - GPT-Modellname, Latenz, event logs
- Der Status `.status = ready` wird **nur bei 100 % OK** gesetzt

- Pfad: `/home/ubuntu/CrownlandAI_new/var/sessions/<botname>/<session_id>.jsonl`  
- Enthält: persona, input, output, latency, embedding_id, fallback_used  
- **Testgatter:** Logging aktiv → sonst **HOLD**

---

## MODULE V1–V6 (Voice & Verhalten)

### V1 – TTS

- Bei TTS-Ausfall oder aktiver Interrupt wird `fallback_audio_bytes()` aus `/data/fallbacks/` verwendet.
- Das Fallback-Audio muss CAB-konform und neutral formuliert sein (keine Entschuldigungen, keine GPT-Bezüge).
- Latenz-Zielwert von GPT bis Audioausgabe: max. `LATENCY_TARGET_MS` (Standard: 500 ms)
- ENV-Parameter:
  - `STREAM_CHUNK_MS` (z. B. 120)
  - `LATENCY_TARGET_MS` (z. B. 500)
- Bei Überschreitung: Logging-Eintrag `"latency_status": "high"`

- Funktion: `generate_tts_audio(text, persona)`  
- Stimmen via ENV (`VOICE_<PERSONA>`)  
- Fehler → `fallback_audio_bytes()` aus `/data/fallbacks/`  
- **Testgatter:** WS-Stream liefert Audio → sonst **HOLD**

---

### V2 – STT (Speech-to-Text)
- Endpoint: `/api/<botname>/asr`  
- Primärer Pfad: OpenAI Whisper (`OPENAI_WHISPER_MODEL`, Standard `whisper-1`, Sprache optional via `OPENAI_WHISPER_LANGUAGE`, leer = Auto-Detection)  
- Streaming-Konfiguration: `WHISPER_CHUNK_SECONDS` (Default 9 s Upload-Slices) + `WHISPER_TIMEOUT_S` (Default 30 s)  
- Fallback-Reihenfolge: Remote Whisper → lokale faster-whisper CPU-Pipeline (`backend/core/asr/local_whisper.py`) → deterministischer Stub (`backend/core/asr/stub.py`)  
- Telemetrie: Latenzen/Kosten laufen über `scripts/ops/log_session.py` (Prometheus-Metriken `crownland_asr_latency_seconds`, `crownland_asr_cost_usd_total`)  
- Datenschutz: Header `x-oa-data-collection-opt-out: true`, Audio sofort löschen (`var/sessions/<botname>/<session>.jsonl` verweist nur auf Hash)  
- Blockiert, wenn io_mode T2T oder T2V ist  
- **Testgatter:** Spracheingabe → Text zurück, Fallback-Kette dokumentiert → sonst **HOLD**

---

### V3 – Replay
- Persona-Wechsel auf letzte Eingabe (Multi-Perspektive)  
- Logging: `replay_from`, `replay_to`, `question_ref`  
- Kein Replay bei Interrupt  
- **Testgatter:** Eine Frage → mehrere Antworten verschiedener Personas → sonst **HOLD**

---

### V4 – Interrupt (Voice)
- Audio wird sofort gestoppt  
- STATE.interrupted = true  
- Neue Frage möglich, alte Antwort verworfen  
- **Testgatter:** Laufende Antwort abgebrochen → sonst **HOLD**

---

### V5 – Embedding-Logik & Anti-Test
- Persona → Embedding-Bundle → bestimmt Stil & Kontext  
- Bei Test-/Trickfragen greift `embedding_guard()` und schreibt `input_guard` + `anti_probe` Events (Detection-Class, Pattern, Rule-Version) ins Session-Log  
- Antworten: humorvoll, persona-spezifisch, **kein GPT-Jargon**  
- **Testgatter:** Provokative Frage → stilgerechte Antwort → sonst **HOLD**

---

### V6 – io_mode
- Gültige Werte: `V2V`, `T2V`, `T2T`, `V2T`  
- Definiert Ein-/Ausgabeformate (Text/Sprache)  
- Konfigurierbar: `POST /api/<botname>/mode`  
- **Testgatter:** Bot verhält sich io_mode-konform → sonst **HOLD**

---

## ABSCHLUSSBEDINGUNG
- `verify_bot.py <botname>` meldet vollständig **grün**  
- `.status = ready` gesetzt  
- Audio/Text-Ausgaben deterministisch  
- Logging aktiv  
- Policies geladen  

**Go-Live:** systemctl-Start erfolgreich, WS-/API-Tests grün. 

## Monitoring Checklist
- Setze `PROMETHEUS_METRICS_TOKEN` in `config/.env` (oder Secret Store) und halte den Wert synchron mit der Prometheus-Token-Datei (`bearer_token_file`).
- Scrape- und Alert-Beispiele findest du in `docs/operations/prometheus.md` (P95-Latenz & Fehler-Rate als Baseline).
- Nach jedem Deploy: `curl -H "Authorization: Bearer $PROMETHEUS_METRICS_TOKEN" http://127.0.0.1:8002/metrics` muss `crownland_*`-Metriken liefern; ohne Token darf nur ein 401/503 zurückkommen.

### Latency Benchmarks (GPT-4o Rollback)
- Zielwerte (voice inkl. TTS): `LATENCY_FIRST_TOKEN_TARGET_MS=1500`, `LATENCY_TOTAL_TARGET_MS=9000` für gpt-4o. Bei GPT-5-Experimenten vor dem Start lockern (`LATENCY_FIRST_TOKEN_TARGET_MS≈26000`, `LATENCY_TOTAL_TARGET_MS≈35000`), sonst laufen alle Turns sofort als `latency_breach`.
- Testverfahren: Zwei Läufe mit `python tests/manual/ws_batch_questions.py --turns 10 --persona altman --sleep 0` fahren – einmal mit `OPENAI_MODEL=gpt-4o`, einmal mit `OPENAI_MODEL=gpt-5`. Beide Runs schreiben JSONL nach `var/sessions/<bot>/<date>/`; danach `python3 scripts/ops/benchmark_sessions.py --bot thevoice --root var/sessions --since <date>` ausführen und die Kennzahlen im QA-Protokoll ablegen.
- Letzter Snapshot (Sessions ab 2025-11-01): gpt-4o first_token p50/p95 ≈ 1.2 s/1.3 s, total p50/p95 ≈ 7.5 s/9.1 s; gpt-5 first_token p50/p95 ≈ 12.4 s/25.6 s, total p50/p95 ≈ 19.5 s/34.8 s. ASR Ø-Latenz p50/p95 1.5 s/5.4 s, Kosten ≈ $0.0015/Turn. Übernimm die Werte in Prometheus-Alerts (siehe `docs/operations/prometheus.md`).
- Deploy-Gate: Wenn Benchmarks/Alerts rot sind, Rollback stoppen oder auf GPT-5 zurückdrehen und Gründe dokumentieren. Prometheus/Grafana: P95 für `crownland_asr_latency_seconds` < 1.2 s, `crownland_rag_latency_seconds` < 0.6 s (anpassen falls Modellwechsel → Prometheus-Regeln aktualisieren).
