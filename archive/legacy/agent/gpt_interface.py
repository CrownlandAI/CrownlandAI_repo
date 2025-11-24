# CrownlandAI GPT-Interface – GPT-4o default (configurable)
# Location: agent/gpt_interface.py
# Purpose: Unified, strict wrapper for OpenAI GPT calls with deterministic parsing.
# Dependencies: openai>=2.6.0, python>=3.11

from __future__ import annotations

import os
import json
import re
from dataclasses import dataclass, asdict
from typing import Any, Dict, Optional, Tuple, List

try:
    from openai import OpenAI  # type: ignore
except Exception:  # pragma: no cover
    OpenAI = None  # type: ignore[assignment]

try:
    from backend.core.openai_utils import (  # type: ignore
        should_use_responses_api,
        get_reasoning_effort,
        get_max_completion_tokens,
    )
except Exception:  # pragma: no cover - keep legacy tool runnable in isolation
    def should_use_responses_api(model: Optional[str]) -> bool:
        try:
            return str(model or "").strip().lower().startswith("gpt-5")
        except Exception:
            return False

    def get_reasoning_effort(default: str = "medium") -> str:
        raw = (os.getenv("OPENAI_REASONING_EFFORT") or default).strip().lower()
        mapping = {"low": "light", "lite": "light", "light": "light", "medium": "medium", "med": "medium", "high": "heavy", "heavy": "heavy"}
        return mapping.get(raw, mapping.get(default, "medium"))

    def get_max_completion_tokens(model: Optional[str]) -> int:
        try:
            raw = int(os.getenv("OPENAI_MAX_COMPLETION_TOKENS", "0"))
        except Exception:
            raw = 0
        if raw > 0:
            return raw
        return 4096 if should_use_responses_api(model) else 800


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


def _collect_output_text(payload: Any) -> str:
    parts: List[str] = []
    seen: set[int] = set()

    def _append(segment: str) -> None:
        seg = segment.strip()
        if not seg:
            return
        if parts and parts[-1] == seg:
            return
        parts.append(seg)

    def _walk(node: Any) -> None:
        if node is None:
            return
        if isinstance(node, str):
            _append(node)
            return
        ident = id(node)
        if ident in seen:
            return
        seen.add(ident)
        if isinstance(node, dict):
            keys = ("text", "content", "value", "delta")
            for key in keys:
                if key in node:
                    _walk(node[key])
            for key, value in node.items():
                if key in keys:
                    continue
                _walk(value)
            return
        if isinstance(node, (list, tuple, set)):
            for item in node:
                _walk(item)
            return
        for attr in ("text", "content", "value", "delta"):
            if hasattr(node, attr):
                try:
                    value = getattr(node, attr)
                except Exception:
                    value = None
                if value is not None:
                    _walk(value)
        if hasattr(node, "model_dump"):
            try:
                dump = node.model_dump()
            except Exception:
                dump = None
            if dump:
                _walk(dump)
            return
        if hasattr(node, "to_dict"):
            try:
                dump = node.to_dict()
            except Exception:
                dump = None
            if dump:
                _walk(dump)

    _walk(payload)
    return " ".join(parts).strip()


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
    Call Chat Completions (OpenAI >=2.6). Returns (assistant_text, usage_meta).
    """
    # Debug-Log: zeigt, ob GPT wirklich aufgerufen werden kann
    print("[DEBUG GPT] OpenAI SDK:", "OK" if OpenAI else "None",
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
    if OpenAI is None:
        raise RuntimeError("OpenAI SDK nicht verfügbar und Dry-Run nicht aktiviert.")
    api_key = (
        os.getenv("OPENAI_API_KEY")
        or os.getenv("OPENAI_API_KEY_GPT5")
        or os.getenv("OPENAI_API_KEY_GPT4O")
    )
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY (oder OPENAI_API_KEY_GPT5/GPT4O) ist nicht gesetzt.")

    client = OpenAI(api_key=api_key)

    use_responses = should_use_responses_api(model)
    max_tokens = get_max_completion_tokens(model)
    reasoning_effort = get_reasoning_effort() if use_responses else None

    if use_responses:
        if not hasattr(client, "responses"):
            raise RuntimeError("Dieses Modell benötigt die Responses-API (openai>=2.6.0).")

        def _coerce_content(raw) -> list[dict[str, str]]:
            blocks: list[dict[str, str]] = []
            if isinstance(raw, str):
                blocks.append({"type": "text", "text": raw})
            elif isinstance(raw, (list, tuple)):
                for item in raw:
                    if isinstance(item, str):
                        blocks.append({"type": "text", "text": item})
                    elif isinstance(item, dict):
                        if "type" in item and "text" in item:
                            blocks.append({"type": str(item["type"]), "text": str(item["text"])})
                        elif "text" in item:
                            blocks.append({"type": "text", "text": str(item["text"])})
                    else:
                        blocks.append({"type": "text", "text": str(item)})
            elif raw is None:
                blocks.append({"type": "text", "text": ""})
            else:
                blocks.append({"type": "text", "text": str(raw)})
            return blocks

        input_messages = [
            {
                "role": msg.get("role", "user"),
                "content": _coerce_content(msg.get("content")),
            }
            for msg in messages
        ]

        request_kwargs = {
            "model": model,
            "input": input_messages,
            "max_output_tokens": max_tokens,
            "reasoning": {"effort": reasoning_effort or get_reasoning_effort()},
        }
        if temperature is not None:
            request_kwargs["temperature"] = temperature

        resp = client.responses.create(**request_kwargs)
        content = _collect_output_text(resp)
        usage = getattr(resp, "usage", None)
        prompt_tokens = None
        completion_tokens = None
        if usage is not None:
            prompt_tokens = getattr(usage, "input_tokens", None) or getattr(usage, "prompt_tokens", None)
            completion_tokens = getattr(usage, "output_tokens", None) or getattr(usage, "completion_tokens", None)
            if hasattr(usage, "model_dump"):
                dump = usage.model_dump()
                prompt_tokens = prompt_tokens or dump.get("input_tokens") or dump.get("prompt_tokens")
                completion_tokens = completion_tokens or dump.get("output_tokens") or dump.get("completion_tokens")
        meta = {
            "finish_reason": getattr(resp, "status", None),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        }
        return content, meta

    resp = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    choice = resp.choices[0]
    message = getattr(choice, "message", None)
    content = ""
    if message is not None:
        content = (getattr(message, "content", None) or "").strip()
    else:
        # Fallback: try dict-style access if SDK changes
        try:
            content = (choice["message"]["content"] or "").strip()
        except Exception:
            content = ""
    usage = getattr(resp, "usage", None)
    meta = {
        "finish_reason": getattr(choice, "finish_reason", None),
        "prompt_tokens": getattr(usage, "prompt_tokens", None) if usage else None,
        "completion_tokens": getattr(usage, "completion_tokens", None) if usage else None,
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
