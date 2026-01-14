"""Shared helpers for bot WebSocket routes."""
from __future__ import annotations

import inspect
import logging
from typing import Any, Dict, Optional, Tuple

from backend.core.guards import friendly_refusal_text, sun_refusal_article
from backend.core.memory import log_turn
from scripts import log_session


async def _maybe_await(value):
    if inspect.isawaitable(value):
        return await value
    return value


class BotDialogCommon:
    """Reusable helpers for guard/telemetry handling in dialog routes."""

    def __init__(self, bot: str, *, logger: Optional[logging.Logger] = None):
        self.bot = bot
        self.log = logger or logging.getLogger(f"crownland.{bot}.dialog")

    async def log_user_prompt(
        self,
        sid: str,
        text: str,
        *,
        persona: str,
        io_mode: str,
        user_id: Optional[str] = None,
        source: str = "ws",
    ) -> None:
        await _maybe_await(
            log_session.log_user_prompt(
                self.bot,
                sid,
                text,
                source=source,
                user_id=user_id,
                persona=persona,
                io_mode=io_mode,
            )
        )

    async def log_guard_event(
        self,
        sid: str,
        guard_result,
        *,
        persona: str,
        io_mode: str,
        user_id: Optional[str] = None,
        source: str = "ws",
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        payload = guard_result.input_event_payload()
        payload.update({"probe": guard_result.is_probe})
        if extra:
            payload.update(extra)
        await _maybe_await(
            log_session.log_event(
                self.bot,
                sid,
                payload,
                persona=persona,
                io_mode=io_mode,
                user_id=user_id,
                source=source,
            )
        )

    async def handle_probe(
        self,
        ws,
        *,
        sid: str,
        guard_result,
        filtered_text: str,
        persona: str,
        io_mode: str,
        user_id: Optional[str] = None,
        source: str = "ws",
        allow_sun_article: bool = False,
    ) -> Tuple[bool, Optional[str]]:
        """
        Handle probe/refusal flow. Returns ``(handled, intent)``.
        """
        if not guard_result.is_probe:
            return False, None

        detection = guard_result.probe
        intent = guard_result.intent
        response_hint = guard_result.response_hint if guard_result.is_probe else None

        event_payload = {
            "type": "anti_probe",
            "persona": persona,
            "io_mode": io_mode,
            "source": "V5-anti_probe_detection",
            "preview": filtered_text[:240],
        }
        if detection:
            try:
                event_payload.update(detection.to_event_payload())
            except Exception:
                pass

        await _maybe_await(
            log_session.log_event(
                self.bot,
                sid,
                event_payload,
                persona=persona,
                io_mode=io_mode,
                source=source,
            )
        )

        persona_key = (persona or "").strip().lower()
        wants_text = (io_mode or "").strip().lower().startswith("text")
        is_sun = persona_key in {"vancouver sun", "the vancouver sun", "sun"}

        if allow_sun_article and is_sun and wants_text:
            article = sun_refusal_article(filtered_text)
            article_payload = article.model_dump()
            message = {
                "type": "bot_response",
                "format": "sun_article",
                "data": article_payload,
            }
            try:
                await ws.send_json(message)
            except Exception:
                self.log.warning("Failed to send sun refusal article", exc_info=True)
            await _maybe_await(
                log_session.log_bot_response(
                    self.bot,
                    sid,
                    {"format": "sun_article", "data": article_payload},
                    source=source,
                    user_id=user_id,
                    persona=persona,
                    io_mode=io_mode,
                    intent=intent,
                )
            )
            await _maybe_await(
                log_turn(
                    session_id=sid,
                    input_text=filtered_text,
                    persona=persona,
                    fallback_used=False,
                    audio_bytes=None,
                    user_id=user_id,
                    bot=self.bot,
                )
            )
            return True, intent

        refusal_text = friendly_refusal_text(
            persona,
            intent=intent,
            response_hint=response_hint,
        )
        message = {
            "type": "bot_response",
            "format": "text",
            "data": {
                "persona": persona,
                "text": refusal_text,
            },
        }
        try:
            await ws.send_json(message)
        except Exception:
            self.log.warning("Failed to send refusal text", exc_info=True)

        await _maybe_await(
            log_session.log_bot_response(
                self.bot,
                sid,
                {"format": "text", "data": message["data"]},
                source=source,
                user_id=user_id,
                persona=persona,
                io_mode=io_mode,
                intent=intent,
            )
        )
        await _maybe_await(
            log_turn(
                session_id=sid,
                input_text=filtered_text,
                persona=persona,
                fallback_used=False,
                audio_bytes=None,
                user_id=user_id,
                bot=self.bot,
            )
        )
        return True, intent
