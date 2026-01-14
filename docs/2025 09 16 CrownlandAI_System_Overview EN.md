Crownland AI – System Overview (EN)

As of: 2025‑09‑16 (UTC)

This revision consolidates the latest Current‑State (2025‑09‑16), Tree‑Dump (2025‑09‑15) and prior System‑Overview (2025‑09‑14). 

CURRENT_STATE 2025 09 07 11.41am

 

2025 09 14 CrownlandAI_System_O…

 

CURRENT_STATE 2025 09 16 11.41am

1) Platform & Runtime

OS: Ubuntu Linux (cloud VM)

Python: 3.12 in project venv

App Layer: FastAPI + Gunicorn (UvicornWorker, 1 worker)

Edge: NGINX (TLS termination & reverse proxy)

Service Control: systemd (crownland@thevoice.service)

Port (SSOT): 127.0.0.1:8002

2) Services & Startup (systemd + AZM)

Unit loads config/.env, runs scripts/ops/preflight.sh %i, then launches Gunicorn from venv.

AZM guards port 8002; only gunicorn processes allowed.

Restart policy: on-failure (AZM remains the zombie‑killer).

3) Directory SSOT
/home/ubuntu/CrownlandAI_new/
├─ backend/                 # FastAPI app, routers, core
├─ bots/
│  └─ thevoice/
│     ├─ prompts/
│     │  ├─ thevoice_1.0_systemprompt.md
│     │  ├─ thevoice_1.0_persona-profile.yaml
│     │  ├─ embedding_index.yaml
│     │  └─ hashes.yaml
│     └─ voice_map.yaml
├─ docs/2025 11 14 CAI NEW governance docs & more/  # Governance set (Core Charter, CAB 2025.1, Behaviour Protocol 2025.2, Ethics Calculus 2025.1, Integrity Framework 2025.1)
├─ config/                  # .env
├─ data/
│  └─ vectorstore/
│     └─ thevoice/
│        └─ all/
│           ├─ faiss.index
│           └─ meta.json
└─ scripts/
   └─ preflight.sh

4) Configuration (.env – audited keys)

PORT=8002

EMBEDDINGS_INDEX=/home/ubuntu/CrownlandAI_new/bots/thevoice/prompts/embedding_index.yaml

EMBEDDINGS_DIR=/home/ubuntu/CrownlandAI_new/data/vectorstore/thevoice

EMBEDDINGS_ARCHIVE= (empty; ZIP flow removed)

THEVOICE_SYSTEMPROMPT_PATH=/home/ubuntu/CrownlandAI_new/bots/thevoice/prompts/thevoice_1.0_systemprompt.md

THEVOICE_PERSONA_PROFILE_PATH=/home/ubuntu/CrownlandAI_new/bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml

THEVOICE_BOTPROFILE_PATH=/home/ubuntu/CrownlandAI_new/bots/thevoice/prompts/thevoice_1.0_botprofile.yaml

GOVERNANCE_DOCS_DIR="/home/ubuntu/CrownlandAI_new/docs/2025 11 14 CAI NEW governance docs & more"

5) Preflight (ExecStartPre) – deterministic gates

Load .env → re‑assert SSOT variables (drift protection).

.status == "ready".

Free port 8002 (lsof/kill‑9) – AZM‑compatible.

Required non‑empty files:

bots/thevoice/prompts/thevoice_1.0_systemprompt.md

bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml

bots/thevoice/prompts/embedding_index.yaml

bots/thevoice/prompts/hashes.yaml

bots/thevoice/voice_map.yaml

Hash gate: hashes.yaml verifies SHA256 for prompt, persona profile, voice_map.yaml, embedding_index.yaml.

FAISS gate: data/vectorstore/thevoice/all/{faiss.index, meta.json} present.

On any mismatch → [FAIL] & exit; otherwise start allowed.

6) Edge (NGINX)

Upstream: 127.0.0.1:8002

WS/HTTP routing (final):

WS /api/thevoice/ws/preload

WS /api/thevoice/ws/dialog

WS /api/thevoice/ws/stream

POST /api/thevoice/persona

POST /api/thevoice/asr

POST /api/thevoice/answer

7) Backend – Routers & Endpoints (FastAPI)

Aggregator mounts all routers under /api/thevoice:
ws_preload, ws_dialog, ws_stream, persona, asr, answer.

Single worker enforces process‑local persona state.

8) Prompting & Retrieval (response flow)

Load system prompt (+ optional system overlay).

Merge persona profile (YAML) with user prompt.

FAISS retrieval using embedding_index.yaml against data/vectorstore/thevoice/** (at least all/).

Prompt assembly: grounding chunks + CAB/Behaviour/Ethics.

LLM (OpenAI) generates response; voice personas → TTS; SUN → JSON article.

Optional: Anti‑Austrix injection if intent_class=manipulation.

9) Embeddings & FAISS

Index (SSOT): bots/thevoice/prompts/embedding_index.yaml

Store: data/vectorstore/thevoice/<persona|all>/{faiss.index, meta.json}

Mandatory: .../all/ exists and passes preflight.

ZIP flow removed (archive var intentionally empty).

10) Security & drift protection

Hash gate blocks unintended changes to core artifacts.

Secrets in .env + voice_map.yaml (no secrets in repo).

AZM prevents non‑gunicorn processes on 8002.

11) Observability & Tests

Logs: journalctl -u crownland@thevoice.service -f (preflight tags [PRE]/[FAIL]/[INFO]).

Smoke tests:

POST /api/thevoice/answer → MP3 bytes

WS handshake → 101 Switching Protocols on /api/thevoice/ws/{preload|dialog|stream}

12) Current status

Preflight / SSOT / Hash gate: green

ENV / paths / port (8002): green

FAISS vectorstore: green

Service & /answer: green

References used (internal docs): Current‑State 2025‑09‑16; Tree‑Dump 2025‑09‑15; System‑Overview 2025‑09‑14. 

CURRENT_STATE 2025 09 07 11.41am

 

2025 09 14 CrownlandAI_System_O…

 

CURRENT_STATE 2025 09 16 11.41am
