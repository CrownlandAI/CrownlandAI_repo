# CrownlandAI GPT-Interface – GPT-4o (configurable)
# Location: agent/gpt_interface.py
# Purpose: Unified, strict wrapper for OpenAI GPT calls with deterministic parsing.
# Dependencies: openai==0.28.x, python>=3.9

from __future__ import annotations

import os
import json
import re
from dataclasses import dataclass, asdict
from typing import Any, Dict, Optional, Tuple

try:
    import openai  # legacy SDK pinned in env (0.28.x)
except Exception as e:  # pragma: no cover
    openai = None  # graceful degradation for dry-runs


# ---------- Data model ----------

@dataclass
class GPTResult:
    ok: bool
    text: str
    python_code: Optional[str] = None
    json_obj: Optional[Dict[str, Any]] = None
    raw: str = ""
    model: str = "gpt-4o"
    finish_reason: Optional[str] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2)


# ---------- Prompt builder ----------

CORE_INSTRUCTIONS = """Du bist ein CrownlandAI-Subsystem. Halte dich strikt an das Crownland Runbook und an die CAB-Prinzipien.
Antwortformat MUSS JSON in einem einzigen ```json ... ```-Block sein, mit genau diesen Feldern:
{
  "text": "<Klartext-Zusammenfassung, max. 8 Sätze>",
  "python_code": "<optional ausführbarer Python-Code oder leer>",
  "data": <optional JSON-Objekt mit strukturierten Ergebnissen oder null>
}
Wenn ein Feld nicht gebraucht wird, setze es auf "" bzw. null. Keine weitere Ausgabe außerhalb des JSON-Blocks.
Schreibe kein Markdown außer dem einen JSON-Codeblock.
"""

TASK_FRAME_TEMPLATE = """[AUFGABE]
Task-ID: {task_id}
Bot: {botname}
Kontext: {task_context}

[RUNBOOK-AUSZUG]
{runbook_text}

[ERWARTETES VERHALTEN]
- Orientierung an RUNBOOK & CAB
- Klare, operative Hinweise oder Auswertung
- KEIN Rollenspiel, KEINE Metadiskussion
"""


def build_messages(task_id: str, botname: str, runbook_text: str, task_context: str = "") -> Tuple[str, list]:
    """Return (model, messages) ready for ChatCompletion."""
    system_msg = CORE_INSTRUCTIONS
    user_msg = TASK_FRAME_TEMPLATE.format(
        task_id=task_id.strip(),
        botname=botname.strip(),
        task_context=(task_context or "").strip(),
        runbook_text=(runbook_text or "—")
    )
    model = os.getenv("OPENAI_MODEL", "gpt-4o")
    messages = [
        {"role": "system", "content": system_msg},
        {"role": "user", "content": user_msg},
    ]
    return model, messages


# ---------- Parsing ----------

JSON_BLOCK_PATTERN = re.compile(
    r"```json\s*(?P<json>{.*?})\s*```",
    re.DOTALL | re.IGNORECASE
)

def extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    m = JSON_BLOCK_PATTERN.search(text or "")
    if not m:
        return None
    try:
        return json.loads(m.group("json"))
    except Exception:
        # attempt lenient repair: strip trailing markdown artifacts
        cleaned = m.group("json").strip()
        try:
            return json.loads(cleaned)
        except Exception:
            return None


# ---------- Invocation ----------

def _chat_completion(model: str, messages: list, temperature: float = 0.2) -> Tuple[str, Dict[str, Any]]:
    """
    Call ChatCompletion (OpenAI 0.28.x). Returns (assistant_text, usage_meta).
    """
    # Debug-Log: zeigt, ob GPT wirklich aufgerufen werden kann
    print("[DEBUG GPT] openai:", "OK" if openai else "None",
          "| KEY:", "gesetzt" if os.getenv("OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY_GPT5") or os.getenv("OPENAI_API_KEY_GPT4O") else "fehlt",
          "| DRYRUN:", os.getenv("CROWNLAND_GPT_DRYRUN") or "–")

    if os.getenv("CROWNLAND_GPT_DRYRUN", "").lower() in ("1", "true", "yes"):
        stub = (
            '```json\\n'
            '{'
            '"text": "DRY-RUN: Keine API-Anfrage gesendet. Dies ist eine Platzhalterantwort für Tests.",'
            '"python_code": "",'
            '"data": {"note": "dry-run"}'
            '}\\n'
            '```'
        )
        return stub, {"finish_reason": "dry_run"}
    if openai is None:
        raise RuntimeError("openai SDK nicht verfügbar und Dry-Run nicht aktiviert.")
    api_key = (
        os.getenv("OPENAI_API_KEY")
        or os.getenv("OPENAI_API_KEY_GPT5")
        or os.getenv("OPENAI_API_KEY_GPT4O")
    )
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY (oder OPENAI_API_KEY_GPT5/GPT4O) ist nicht gesetzt.")
    openai.api_key = api_key

    resp = openai.ChatCompletion.create(
        model=model,
        messages=messages,
        temperature=temperature,
    )
    choice = resp["choices"][0]
    content = choice["message"]["content"]
    usage = resp.get("usage", {})
    meta = {
        "finish_reason": choice.get("finish_reason"),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
    }
    return content, meta


def gpt_model_task(task_id: str, botname: str, runbook_text: str, task_context: str = "", temperature: float = 0.2) -> GPTResult:
    """
    High-level entry: Build messages, invoke the configured model, parse into GPTResult.
    """
    model, messages = build_messages(task_id, botname, runbook_text, task_context)
    content, meta = _chat_completion(model, messages, temperature=temperature)

    parsed = extract_json_block(content)
    text = ""
    py = None
    data = None
    if isinstance(parsed, dict):
        text = str(parsed.get("text", "")).strip()
        py = parsed.get("python_code") or None
        data = parsed.get("data") if isinstance(parsed.get("data"), (dict, list)) else None
    else:
        text = content.strip()

    return GPTResult(
        ok=True if parsed else False,
        text=text,
        python_code=py if py else None,
        json_obj=data if data is not None else None,
        raw=content,
        model=model,
        finish_reason=meta.get("finish_reason"),
        prompt_tokens=meta.get("prompt_tokens"),
        completion_tokens=meta.get("completion_tokens"),
    )


# Convenience alias expected by agent code
def generate_response(task_id: str, botname: str, runbook_text: str, task_context: str = "") -> Dict[str, Any]:
    """
    Returns a dict with keys: ok, text, python_code, json_obj, raw, model, finish_reason, prompt_tokens, completion_tokens.
    """
    res = gpt_model_task(task_id=task_id, botname=botname, runbook_text=runbook_text, task_context=task_context)
    d = asdict(res)
    # Backwards compatibility: rename json_obj -> data in plain dict
    d["data"] = d.pop("json_obj", None)
    return d

# Backwards compatibility for legacy imports
def gpt_4o_task(task_id: str, botname: str, runbook_text: str, task_context: str = "", temperature: float = 0.2) -> GPTResult:
    return gpt_model_task(task_id=task_id, botname=botname, runbook_text=runbook_text, task_context=task_context, temperature=temperature)
