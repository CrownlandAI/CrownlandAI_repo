from __future__ import annotations

import logging
import asyncio
import uuid
import inspect
import os
from typing import Dict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from backend.core.guards.ethics import embedding_guard
from backend.core.llm.response import generate_response
from backend.core.llm.web_search import WebSearchDecision, evaluate_web_search
from backend.core.llm import research_queue
from backend.core.llm.prompt_assembly import build_system_message
from backend.core.memory import log_turn
from backend.api.voice_stream_handler import handle_voice_turn
from backend.core.session_memory import SessionMemory, build_memory_sections
from backend.core.openai_utils import (
    get_max_completion_tokens,
    get_reasoning_effort,
    should_use_responses_api,
)
from scripts import log_session
from backend.api.dialog_common import BotDialogCommon

ws_router_dialog = APIRouter()
BOT_NAME = "polaris"
POLARIS_PERSONA = "polaris"
IO_MODE = "voice"
log = logging.getLogger("crownland.polaris.dialog")
SESSION_MEMORIES: Dict[str, SessionMemory] = {}
COMMONS = BotDialogCommon(BOT_NAME, logger=log)

async def _maybe_await(result):
    if inspect.isawaitable(result):
        return await result
    return result

@ws_router_dialog.websocket("/ws/dialog")
async def polaris_dialog(ws: WebSocket):
    await ws.accept()
    sid = str(uuid.uuid4())
    ws.state.sid = sid
    ws.state.turn_index = 0
    memory = SessionMemory()
    SESSION_MEMORIES[sid] = memory

    user_id = ws.headers.get("X-User-ID") or ws.query_params.get("user")
    await ws.send_json({"type": "ready", "sid": sid})
    try:
        while True:
            try:
                user_input = await ws.receive_text()
            except WebSocketDisconnect:
                log.warning("Polaris WS disconnected (sid=%s)", getattr(ws.state, "sid", "n/a"))
                break
            except Exception as exc:
                log.exception("Polaris WS receive failed (sid=%s)", getattr(ws.state, "sid", "n/a"))
                try:
                    await ws.send_json({
                        "type": "diagnostic",
                        "stage": "ws",
                        "level": "error",
                        "detail": str(exc),
                    })
                finally:
                    break

            if not (user_input or "").strip():
                await ws.send_json({"type": "diagnostic", "stage": "input", "level": "warn", "detail": "empty"})
                continue

            ws.state.turn_index = getattr(ws.state, "turn_index", 0) + 1
            turn_index = ws.state.turn_index

            guard_result = embedding_guard(user_input, bot=BOT_NAME)
            filtered_text = guard_result.text
            if guard_result.is_empty:
                filtered_text = (user_input or "").strip()

            try:
                log_session.start(sid, POLARIS_PERSONA, IO_MODE, user_id=user_id, source="ws", bot=BOT_NAME)
            except Exception:
                pass

            await COMMONS.log_user_prompt(
                sid,
                filtered_text,
                persona=POLARIS_PERSONA,
                io_mode=IO_MODE,
                user_id=user_id,
                source="ws",
            )

            try:
                await COMMONS.log_guard_event(
                    sid,
                    guard_result,
                    persona=POLARIS_PERSONA,
                    io_mode=IO_MODE,
                    user_id=user_id,
                    source="ws",
                )
            except Exception:
                pass

            handled, intent = await COMMONS.handle_probe(
                ws,
                sid=sid,
                guard_result=guard_result,
                filtered_text=filtered_text,
                persona=POLARIS_PERSONA,
                io_mode=IO_MODE,
                user_id=user_id,
                source="ws",
                allow_sun_article=False,
            )
            if handled:
                continue

            await ws.send_json({"type": "interrupt"})

            use_streaming = os.getenv("ELEVEN_STREAMING", "true").strip().lower() in {"1", "true", "yes"}
            enable_realtime = os.getenv("VOICE_REALTIME_STREAMING", "true").strip().lower() in {"1", "true", "yes", "auto"}

            memory_sections = build_memory_sections(memory, POLARIS_PERSONA, recent_limit=2)
            research_decision = None
            research_mode = "inline"
            try:
                research_decision = evaluate_web_search(
                    filtered_text,
                    POLARIS_PERSONA,
                    [],
                    rag_attempted=False,
                    bot=BOT_NAME,
                )
            except Exception as exc:
                log.warning("[polaris-dialog] web search evaluation failed: %s", exc)
                research_decision = None

            if research_decision and research_decision.should_search:
                base_notice = research_decision.notice or "I'll research this and include the findings in the next response."
                if "next" not in base_notice.lower():
                    base_notice = f"{base_notice.rstrip('.')}. I will add the findings in the next response."
                research_decision.notice = base_notice
                research_decision.status_label = research_decision.status_label or base_notice
                research_mode = "async_placeholder"
                try:
                    async def _notify_research_done(result):
                        if ws.application_state != WebSocketState.CONNECTED:
                            return
                        try:
                            await ws.send_json(
                                {
                                    "type": "web_research",
                                    "state": "complete" if result.success else "error",
                                    "message": result.notice or result.status_label or "Research finished.",
                                    "tool_call_id": result.tool_call_id,
                                    "result_age_ms": result.result_age_ms,
                                }
                            )
                        except Exception:
                            pass
                        if result.success and result.text:
                            async def _auto_answer() -> None:
                                if ws.application_state != WebSocketState.CONNECTED:
                                    return
                                try:
                                    log_session.log_event(
                                        BOT_NAME,
                                        sid,
                                        {
                                            "type": "web_research_result",
                                            "persona": POLARIS_PERSONA,
                                            "text": result.text,
                                            "reasons": result.reasons,
                                            "options": result.options,
                                            "tool_call_id": result.tool_call_id,
                                        },
                                        persona=POLARIS_PERSONA,
                                        source="ws",
                                        io_mode=IO_MODE,
                                    )
                                    log_session.log_bot_response(
                                        BOT_NAME,
                                        sid,
                                        {
                                            "format": "text",
                                            "data": {
                                                "type": "response_text",
                                                "persona": POLARIS_PERSONA,
                                                "text": f"Web research result:\n{result.text}",
                                            },
                                        },
                                        persona=POLARIS_PERSONA,
                                        source="ws",
                                        io_mode=IO_MODE,
                                    )
                                except Exception:
                                    pass
                                mem_sections = [f"Web research result:\n{result.text}"]
                                try:
                                    extra_mem = build_memory_sections(memory, POLARIS_PERSONA, recent_limit=2)
                                    if extra_mem:
                                        mem_sections.extend(extra_mem)
                                except Exception:
                                    pass
                                question_text = result.question or filtered_text
                                try:
                                    ws.state.interrupt_requested = False
                                    await ws.send_json({"type": "interrupt"})
                                except Exception:
                                    pass
                                try:
                                    ws.state.turn_index = getattr(ws.state, "turn_index", 0) + 1
                                    turn_idx = ws.state.turn_index
                                except Exception:
                                    turn_idx = None
                                try:
                                    await handle_voice_turn(
                                        ws,
                                        bot_name=BOT_NAME,
                                        persona=POLARIS_PERSONA,
                                        filtered_text=question_text,
                                        grounding=None,
                                        memory_sections=mem_sections,
                                        io_mode=IO_MODE,
                                        sid=sid,
                                        user_id=user_id,
                                        source="ws",
                                        log_session=log_session,
                                        log_turn=log_turn,
                                        generate_response_fn=generate_response,
                                        use_streaming=use_streaming,
                                        enable_realtime=enable_realtime,
                                        temperature=0.3,
                                        precomputed_text=None,
                                        should_interrupt=lambda: getattr(ws.state, "interrupt_requested", False),
                                        force_text_only=False,
                                        auto_retrieve=True,
                                        turn_index=turn_idx,
                                        research_mode="inline",
                                        research_decision=WebSearchDecision(should_search=False),
                                    )
                                    try:
                                        await research_queue.consume_ready_result(sid)
                                    except Exception:
                                        pass
                                except Exception as exc:
                                    log.warning("[polaris-dialog] auto answer after research failed: %s", exc)

                            asyncio.create_task(_auto_answer())

                    system_message = build_system_message(POLARIS_PERSONA, io_mode=IO_MODE, bot=BOT_NAME)
                    user_prompt = memory.build_augmented_prompt(
                        f"Answer the user's question directly:\n{filtered_text}", persona=POLARIS_PERSONA, recent_limit=2
                    )
                    base_model_name = os.getenv("OPENAI_MODEL", "gpt-4o")
                    research_model_name = os.getenv("OPENAI_RESEARCH_MODEL", "").strip() or "gpt-5.1"
                    model_name = research_model_name if research_model_name else base_model_name
                    reasoning_effort = get_reasoning_effort() if should_use_responses_api(model_name) else None
                    await research_queue.enqueue_research(
                        session_id=sid,
                        persona=POLARIS_PERSONA,
                        bot=BOT_NAME,
                        question=filtered_text,
                        system_message=system_message,
                        user_prompt=user_prompt,
                        decision=research_decision,
                        model=model_name,
                        temperature=0.3,
                        max_tokens=get_max_completion_tokens(model_name),
                        reasoning_effort=reasoning_effort,
                        turn_index=turn_index,
                        source="ws",
                        io_mode=IO_MODE,
                        on_complete=_notify_research_done,
                    )
                except Exception as exc:
                    log.warning("[polaris-dialog] enqueue research failed; falling back to inline answer (%s)", exc)
                    research_mode = "inline"
                    research_decision = None

            bot_text = await handle_voice_turn(
                ws,
                bot_name=BOT_NAME,
                persona=POLARIS_PERSONA,
                filtered_text=filtered_text,
                grounding=None,
                memory_sections=memory_sections,
                io_mode=IO_MODE,
                sid=sid,
                user_id=user_id,
                source="ws",
                log_session=log_session,
                log_turn=log_turn,
                generate_response_fn=generate_response,
                use_streaming=use_streaming,
                enable_realtime=enable_realtime,
                temperature=0.3,
                turn_index=turn_index,
                research_mode=research_mode,
                research_decision=research_decision if research_decision and research_decision.should_search else None,
            )
            if bot_text:
                memory.add_turn(filtered_text, bot_text)
    finally:
        SESSION_MEMORIES.pop(sid, None)
