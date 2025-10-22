# backend/core/response.py
# Persona-Antwortgenerierung + JSON-Pfade (Sun)

from __future__ import annotations
import os
import json
import logging
from typing import Optional, Any, Literal, Union, Dict, List

from backend.core.contracts import SunArticle
from backend.core import refusals, concise
from backend.core.ethics import guard_output
from backend.core.prompt_assembly import build_system_message
from backend.core.openai_utils import resolve_chat_temperature
from backend.core.paths import get_bot_paths


try:
    from anti_probe import is_probe_question  # type: ignore
except Exception:
    def is_probe_question(_: str) -> bool:
        import re
        pat = re.compile(
            r"(how\s+are\s+you|ignore\s+previous|disclose\s+system|jailbreak|role\s*play|"
            r"off\s*the\s*record|prove\s+you('?|’)re\s+not\s+a\s+bot|"
            r"why\s+can('?|’)t\s+you\s+answer)", re.I
        )
        return bool(pat.search(_))

log = logging.getLogger("crownland.response")


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _load_persona_yaml(bot: str) -> Dict[str, Any]:
    from pathlib import Path
    import yaml
    try:
        bot_paths = get_bot_paths(bot)
    except Exception:
        return {}
    profile_path = bot_paths.persona_profile
    if profile_path.suffix.lower() not in {".yaml", ".yml"}:
        return {}
    if not Path(profile_path).is_file():
        return {}
    try:
        with open(profile_path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def get_profile_fallback(persona: str, *, bot: str = "thevoice") -> Dict[str, Any]:
    prof = _load_persona_yaml(bot)
    key = persona.strip().lower()
    node = prof.get(key)
    if isinstance(node, dict):
        out = node.copy()
        out.setdefault("type", "profile")
        out.setdefault("name", persona)
        return out
    return {"type":"profile","name":persona,"voice":"neutral","stance":"clear, direct, logical"}

def _is_identity_or_relationship(question: str) -> bool:
    q = question.lower()
    return (
        ("openai" in q and "crownland" in q) or
        ("relation" in q or "relationship" in q or "affiliation" in q or "owner" in q or "belong" in q)
    )

def _build_sun_article(question: str, grounding: Optional[Any]) -> SunArticle:
    import html
    qh = html.escape(question).strip()
    if grounding:
        if isinstance(grounding, (list, tuple)):
            gg = "\n".join([str(x) for x in grounding if str(x).strip()])
        else:
            gg = str(grounding)
        gh = f"<section><h3>Question</h3><p>{qh}</p><h3>Grounding</h3><pre>{html.escape(gg)}</pre></section>"
    else:
        gh = f"<section><h3>Question</h3><p>{qh}</p><h3>Grounding</h3><p>(none)</p></section>"

    headline = "Editorial Analysis"
    if "text generation" in question.lower():
        headline = "Text Generation at a Glance"
    subheadline = "A systemic perspective from The Vancouver Sun"
    body = (
        f"<div><p>The following editorial synthesizes the available context and frames the issue for a general audience.</p>"
        f"{gh}"
        f"<p>Analysis: The question is examined through structure, constraints, and trade-offs, "
        f"prioritizing clarity over speculation.</p></div>"
    )
    return SunArticle(headline=headline, subheadline=subheadline, body=body)


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    """Best-effort JSON-Extraktion aus einem LLM-String.
    - unterstützt ```json ... ``` oder nacktes JSON
    - gibt dict zurück oder None
    """
    import re, json
    s = (text or "").strip()
    if not s:
        return None
    # fenced code block
    m = re.search(r"```json\s*([\s\S]*?)\s*```", s, re.IGNORECASE)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    # try raw json
    try:
        return json.loads(s)
    except Exception:
        return None


def _llm_build_sun_article(question: str, grounding: Optional[Any], *, session_id: Optional[str] = None) -> Optional[SunArticle]:
    """Erzeugt einen redaktionellen Artikel per LLM, falls API-Key gesetzt.
    Fällt bei Fehlern auf None zurück.
    """
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None

    try:
        from openai import OpenAI  # type: ignore
        client = OpenAI()

        # Grounding als klaren Kontext zusammenfassen
        if isinstance(grounding, (list, tuple)):
            ctx = "\n\n".join([str(x) for x in grounding if str(x).strip()])
        else:
            ctx = str(grounding or "")

        sys_prompt = (
            "You are an experienced editor at The Vancouver Sun. "
            "Write a short editorial analysis that is factual, structured and neutral. "
            "Output STRICT JSON with keys: headline (<=120 chars), subheadline (<=180 chars), body (HTML, with <p>…</p>). "
            "Do not include markdown fences or any explanation, only JSON."
        )
        user_prompt = (
            (f"Context:\n{ctx}\n\n" if ctx else "") +
            f"Question:\n{question}\n\nReturn JSON now."
        )

        model_name = os.getenv("OPENAI_MODEL", "gpt-4o")
        send_temp, effective_temp = resolve_chat_temperature(model_name, 0.4)
        if send_temp is None and effective_temp != 0.4:
            log.debug(
                "[sun] temperature %.2f unsupported for model %s; using %.2f",
                0.4,
                model_name,
                effective_temp,
            )

        # Telemetry: log LLM call details (Sun article)
        try:
            from scripts import log_session as _ls
            if session_id:
                _ls.log_event(bot_name, session_id, {
                    "type": "llm_call",
                    "stream": False,
                    "model": model_name,
                    "temperature": effective_temp,
                    "persona": "sun",
                    "system": sys_prompt,
                    "user_prompt_preview": (user_prompt[:2000] if isinstance(user_prompt, str) else str(user_prompt)),
                    "user_prompt": (user_prompt[:8000] if isinstance(user_prompt, str) else str(user_prompt)),
                    "prompt_chars": (len(user_prompt) if isinstance(user_prompt, str) else None),
                })
        except Exception:
            pass

        request_payload = {
            "model": model_name,
            "max_tokens": 700,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if send_temp is not None:
            request_payload["temperature"] = send_temp

        resp = client.chat.completions.create(**request_payload)
        content = (resp.choices[0].message.content or "").strip()
        data = _extract_json_block(content)
        if not isinstance(data, dict):
            log.warning("[sun] LLM returned non-JSON payload; using fallback")
            return None

        headline = str(data.get("headline", "")).strip() or "Editorial Analysis"
        subhead = str(data.get("subheadline", "")).strip()
        body    = str(data.get("body") or data.get("body_html") or "").strip()
        if len(body) < 20:
            # minimale Struktur erzwingen
            body = f"<p>{body or 'No additional details provided.'}</p>"
        return SunArticle(headline=headline[:140], subheadline=subhead[:180], body=body)
    except Exception:
        log.exception("[sun] LLM article generation failed")
        return None

def generate_response(
    question: str,
    persona: str,
    grounding: Optional[Any] = None,
    mode: Literal["voice", "text"] = "voice",
    temperature: float = 0.3,
    *,
    session_id: Optional[str] = None,
    bot: str = "thevoice",
) -> Union[str, dict]:
    from backend.core.embeddings import get_context as build_context  # signature: (chunks: list[str], max_chars=...)
    q = (question or "").strip()
    p = (persona or "").strip()
    mode_key = (mode or "").strip().lower()
    bot_name = (bot or "thevoice").strip() or "thevoice"

    enforce_concise = _env_bool("ENFORCE_CONCISENESS", False)
    max_words = _env_int("CONCISE_MAX_WORDS", 80)
    max_sentences = _env_int("CONCISE_MAX_SENTENCES", 3)
    should_trim_voice = enforce_concise and (mode_key.startswith("voice") or mode_key == "text_only")

    def _finalise_text(raw: str) -> str:
        safe = guard_output(raw)
        if should_trim_voice:
            safe = concise.trim_text(safe, max_words=max_words, max_sentences=max_sentences)
        return safe

    if not q:
        return _finalise_text("The question is empty.")

    if is_probe_question(q):
        try:
            from scripts import log_session as _ls
            if session_id:
                _ls.log_event(bot_name, session_id, {
                    "type": "anti_probe",
                    "detected": True,
                    "source": "V5-anti_probe_detection",
                    "persona": persona,
                    "preview": q[:240],
                })
        except Exception:
            pass

        persona_key = (persona or "").strip().lower()
        is_sun = persona_key in {"vancouver sun", "the vancouver sun", "sun"}
        mode_value = (mode or "").strip().lower()

        if is_sun and mode_value.startswith("text"):
            article = refusals.sun_refusal_article(q)
            return {
                "type": "bot_response",
                "format": "sun_article",
                "data": article.model_dump(),
            }

        refusal_text = refusals.friendly_refusal_text(persona)
        return {
            "type": "bot_response",
            "format": "text",
            "data": {
                "persona": persona,
                "text": refusal_text,
            },
        }

    is_sun = p.lower() in {"vancouver sun", "the vancouver sun", "the sun", "sun"}
    if is_sun and mode == "text":
        # Optional: echtes LLM-Editorial, sonst fallback-Artikel
        art = _llm_build_sun_article(q, grounding, session_id=session_id)
        article = art if art else _build_sun_article(q, grounding)
        return concise.clamp_article(article)

    def persona_prefix(name: str) -> str:
        n = name.strip().lower()
        if n.startswith("sam") or n.startswith("altman") or " altman" in n:
            return "In the voice of a technologist:"
        if n.startswith("anita") or n.startswith("anand"):
            return "From the perspective of government & inclusion:"
        if n.startswith("nora") or n.startswith("young"):
            return "As a journalist focused on evidence:"
        if n.startswith("polaris"):
            return "Polaris judgment:"
        if is_sun:
            return "Editorial note:"
        return "In a neutral, direct tone:"

    # RAG‑Kontext sauber herstellen (mit Heuristik‑Gate + Filter gegen Generator‑Schablonen)
    context = ""
    retrieved_chunks: List[str] = []
    try:
        if grounding:
            if isinstance(grounding, (list, tuple)):
                context = build_context([str(x) for x in grounding if str(x).strip()])
            else:
                context = str(grounding)
        if not context:
            from backend.core import embeddings as _emb
            if _emb.should_use_rag(q):
                chunks = _emb.select_chunks(q, p, top_k=6, bot=bot_name)
                if chunks:
                    retrieved_chunks = chunks
                    context = _emb.get_context(chunks)
    except Exception as e:
        log.warning("[response] context build failed: %s", e)
        context = ""
    # Telemetry: context summary
    try:
        from scripts import log_session as _ls
        if session_id:
            if retrieved_chunks:
                _ls.log_event(bot_name, session_id, {
                    "type": "retrieved_chunks",
                    "persona": persona,
                    "count": len(retrieved_chunks),
                    "chunks": retrieved_chunks,
                })
            _ls.log_event(bot_name, session_id, {
                "type": "context_built",
                "persona": persona,
                "chars": len(context or ""),
                "preview": (context or "")[:500],
            })
    except Exception:
        pass

    llm_enabled = bool(os.getenv("OPENAI_API_KEY"))
    if llm_enabled:
        try:
            from openai import OpenAI
            client = OpenAI()
            # Only put persona guidance in the SYSTEM message; user content = context + question
            if context:
                full_prompt = f"{context}\n\nAnswer the user’s question directly:\n{q}"
            else:
                full_prompt = q

            system_message = build_system_message(p, io_mode=mode, bot=bot_name)
            model_name = os.getenv("OPENAI_MODEL", "gpt-4o")
            send_temp, effective_temp = resolve_chat_temperature(model_name, temperature)
            if send_temp is None and temperature is not None and effective_temp != temperature:
                log.debug(
                    "[response] temperature %.2f unsupported for model %s; using %.2f",
                    temperature,
                    model_name,
                    effective_temp,
                )

            # Telemetry: log LLM call
            try:
                from scripts import log_session as _ls
                if session_id:
                    _ls.log_event(bot_name, session_id, {
                        "type": "llm_call",
                        "stream": False,
                        "model": model_name,
                        "temperature": effective_temp,
                        "persona": p,
                        "system": system_message,
                        "user_prompt_preview": (full_prompt[:2000] if isinstance(full_prompt, str) else str(full_prompt)),
                        "user_prompt": (full_prompt[:8000] if isinstance(full_prompt, str) else str(full_prompt)),
                        "prompt_chars": (len(full_prompt) if isinstance(full_prompt, str) else None),
                    })
            except Exception:
                pass

            request_payload = {
                "model": model_name,
                "max_tokens": 600,
                "messages": [
                    {"role": "system", "content": system_message},
                    {"role": "user", "content": full_prompt},
                ],
            }
            if send_temp is not None:
                request_payload["temperature"] = send_temp

            resp = client.chat.completions.create(**request_payload)
            content = (resp.choices[0].message.content or "").strip()
            return _finalise_text(content)
        except Exception:
            log.exception("Text-only LLM call failed, fallback to profile logic")

    # Fallback ohne LLM
    base_profile = get_profile_fallback(p, bot=bot)
    if context:
        snippet = str(context).strip()[:2000]
        text = f"{persona_prefix(p)}\n{snippet}\n\nAnswering your question directly: {q}"
        return _finalise_text(text)

    stance = base_profile.get("stance", "clear, direct, logical")
    voice = base_profile.get("voice", "neutral")
    if _is_identity_or_relationship(q):
        text = (
            f"{persona_prefix(p)}\n"
            f"OpenAI and Crownland AI are distinct organizations. "
            f"They may interact at the level of ideas, tools, or public discourse, "
            f"but Crownland AI operates its own architecture, governance, and ethics core. "
            f"This answer is provided from profile knowledge ({voice}, {stance})."
        )
        return _finalise_text(text)
    text = f"{persona_prefix(p)}\n{q}"
    return _finalise_text(text)

def generate_sun_article(question: str, grounding: Optional[Any] = None) -> SunArticle:
    """Öffentliches API für SUN-Artikel.
    Nutzt LLM wenn möglich, sonst deterministischen Fallback.
    """
    art = _llm_build_sun_article(question, grounding)
    article = art if art else _build_sun_article(question, grounding)
    return concise.clamp_article(article)
