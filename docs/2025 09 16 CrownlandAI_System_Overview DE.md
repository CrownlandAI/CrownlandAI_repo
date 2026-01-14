Crownland AI – System Overview

Stand: 2025‑09‑16 (UTC)

Basis dieser Fassung: Current‑State 2025‑09‑16, Tree‑Dump 2025‑09‑15, System‑Overview 2025‑09‑14. 

CURRENT_STATE 2025 09 07 11.41am

 

2025 09 14 CrownlandAI_System_O…

 

CURRENT_STATE 2025 09 16 11.41am

1) Plattform & Laufzeit

OS: Ubuntu Linux (Cloud‑VM)

Python: 3.12 im projektlokalen venv

App Layer: FastAPI + Gunicorn (UvicornWorker, 1 Worker)

Edge: NGINX (TLS‑Termination & Reverse‑Proxy)

Service‑Control: systemd (templated Unit crownland@thevoice.service)

Port (SSOT): 127.0.0.1:8002

2) Dienste & Start (systemd + AZM)

Unit lädt config/.env, führt scripts/ops/preflight.sh %i aus und startet danach Gunicorn aus dem venv.

AZM (Anti‑Zombie‑Monitor) schützt Port 8002; nur gunicorn‑Prozesse erlaubt.

Restart‑Policy: on-failure (AZM bleibt Autorität für Zombie‑Kills).

3) Verzeichnis‑SSOT
/home/ubuntu/CrownlandAI_new/
├─ backend/                 # FastAPI-App, Router, Core
├─ bots/
│  └─ thevoice/
│     ├─ prompts/
│     │  ├─ thevoice_1.0_systemprompt.md
│     │  ├─ thevoice_1.0_persona-profile.yaml
│     │  ├─ embedding_index.yaml
│     │  └─ hashes.yaml
│     └─ voice_map.yaml
├─ docs/2025 11 14 CAI NEW governance docs & more/  # Governance-Set (Core Charter, CAB 2025.1, Behaviour Protocol 2025.2, Ethics Calculus 2025.1, Integrity Framework 2025.1)
├─ config/                  # .env (Konfiguration & Keys)
├─ data/
│  └─ vectorstore/
│     └─ thevoice/
│        └─ all/
│           ├─ faiss.index
│           └─ meta.json
└─ scripts/
   └─ preflight.sh          # ExecStartPre-Gates

4) Konfiguration (.env – geprüfte Schlüssel)

PORT=8002

EMBEDDINGS_INDEX=/home/ubuntu/CrownlandAI_new/bots/thevoice/prompts/embedding_index.yaml

EMBEDDINGS_DIR=/home/ubuntu/CrownlandAI_new/data/vectorstore/thevoice

EMBEDDINGS_ARCHIVE= (leer; ZIP‑Flow deaktiviert)

THEVOICE_SYSTEMPROMPT_PATH=/home/ubuntu/CrownlandAI_new/bots/thevoice/prompts/thevoice_1.0_systemprompt.md

THEVOICE_PERSONA_PROFILE_PATH=/home/ubuntu/CrownlandAI_new/bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml

THEVOICE_BOTPROFILE_PATH=/home/ubuntu/CrownlandAI_new/bots/thevoice/prompts/thevoice_1.0_botprofile.yaml

GOVERNANCE_DOCS_DIR="/home/ubuntu/CrownlandAI_new/docs/2025 11 14 CAI NEW governance docs & more"

5) Preflight (ExecStartPre) – deterministische Gates

.env laden → SSOT‑Pfade erneut festsetzen (Drift‑Schutz).

.status == "ready".

Port 8002 freiräumen (lsof/kill‑9) – AZM‑kompatibel.

Pflichtdateien (non‑empty):

bots/thevoice/prompts/thevoice_1.0_systemprompt.md

bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml

bots/thevoice/prompts/embedding_index.yaml

bots/thevoice/prompts/hashes.yaml

bots/thevoice/voice_map.yaml

Hash‑Gate: hashes.yaml validiert SHA256 für Systemprompt, Persona‑Profile, voice_map.yaml, embedding_index.yaml.

FAISS‑Gate: data/vectorstore/thevoice/all/{faiss.index, meta.json} vorhanden.

Bei Abweichung → [FAIL] & Exit; sonst Start frei.

6) Edge (NGINX)

Upstream: 127.0.0.1:8002

WS/HTTP‑Routing (final):

WS /api/thevoice/ws/preload

WS /api/thevoice/ws/dialog

WS /api/thevoice/ws/stream

POST /api/thevoice/persona

POST /api/thevoice/asr

POST /api/thevoice/answer

7) Backend – Router & Endpunkte (FastAPI)

Aggregator bindet alle Router unter /api/thevoice ein:
ws_preload, ws_dialog, ws_stream, persona, asr, answer.

1 Worker erzwingt prozesslokalen Persona‑State (keine Race‑Conditions).

8) Prompting & Retrieval (Antwortfluss)

Systemprompt (+ optional System‑Overlay) laden.

Persona‑Profil (YAML) + User‑Prompt.

FAISS‑Retrieval: gezielte Auswahl anhand embedding_index.yaml gegen data/vectorstore/thevoice/** (mind. all/).

Prompt‑Assembly: Grounding‑Chunks + Policies (CAB/Behaviour/Ethics).

LLM (OpenAI) generiert Antwort; Voice‑Personas → TTS; SUN → JSON‑Artikel.

Optional: Anti‑Austrix‑Injection bei intent_class=manipulation.

9) Embeddings & FAISS

Index (SSOT): bots/thevoice/prompts/embedding_index.yaml

Store: data/vectorstore/thevoice/<persona|all>/{faiss.index, meta.json}

Pflicht: .../all/ existiert und ist konsistent.

Keine ZIP‑Embeddings mehr (Archiv‑Variable bleibt leer).

10) Sicherheit & Drift‑Schutz

Hash‑Gate verhindert unbeabsichtigte Änderungen an Kernartefakten.

Secrets: in .env + voice_map.yaml (keine Secrets im Repo).

AZM verhindert Fremdprozesse auf 8002.

11) Observability & Tests

Logs: journalctl -u crownland@thevoice.service -f (Preflight‑Tags [PRE]/[FAIL]/[INFO]).

Smoke‑Tests:

curl -X POST http://127.0.0.1:8002/api/thevoice/answer → MP3‑Bytes

WS‑Handshake → 101 Switching Protocols auf /api/thevoice/ws/{preload|dialog|stream}

12) Aktueller Status

Preflight / SSOT / Hash‑Gate: grün

ENV / Pfade / Ports (8002): grün

FAISS Vectorstore: grün

Dienststart & /answer: grün

Verwendete Referenzen (interne Doks): Current‑State 2025‑09‑16; Tree‑Dump 2025‑09‑15; System‑Overview 2025‑09‑14. 

CURRENT_STATE 2025 09 07 11.41am

 

2025 09 14 CrownlandAI_System_O…

 

CURRENT_STATE 2025 09 16 11.41am
