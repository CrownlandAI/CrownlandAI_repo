"""
Best-effort bridge to persist existing FastAPI log events into Django models.

Safe to import from non-Django contexts: it no-ops if Django is unavailable.

Improvements:
- Ensures a sane default for DJANGO_SETTINGS_MODULE so django.setup() works
  when the FastAPI app is the entrypoint.
- Executes ORM writes in a background thread when called from an async
  context to avoid SynchronousOnlyOperation under Django 5.
"""
from __future__ import annotations

from typing import Any, Optional
import os
import threading
import asyncio


def _safe_import_models():
    try:
        # Ensure Django is initialized
        # Provide a default settings module if none is set
        os.environ.setdefault(
            "DJANGO_SETTINGS_MODULE",
            "server.crownland_site.crownland_site.settings",
        )

        import django  # type: ignore
        from django.apps import apps  # type: ignore
        if not apps.ready:
            try:
                django.setup()
            except Exception:
                pass
        from .models import ConversationSession, Interaction  # type: ignore
        return ConversationSession, Interaction
    except Exception:
        return None, None


from typing import Optional


def ensure_session(
    bot_name: str,
    session_id: str,
    persona: str = "",
    source: str = "voice",
    client_ip: str = "",
    user_agent: str = "",
    user_id: Optional[int] = None,
):
    ConversationSession, _ = _safe_import_models()
    if ConversationSession is None:
        return None
    from django.utils import timezone  # type: ignore
    try:
        # Use provided session_id if it looks like a UUID; otherwise create one
        import uuid as _uuid
        try:
            sid_uuid = _uuid.UUID(str(session_id))
        except Exception:
            sid_uuid = _uuid.uuid4()
        obj, _created = ConversationSession.objects.get_or_create(
            id=sid_uuid,
            defaults={
                "bot_name": bot_name or "thevoice",
                "persona": persona or "",
                "source": source or "voice",
                "client_ip": client_ip or "",
                "user_agent": user_agent or "",
            },
        )
        # Update persona/source if supplied and changed
        changed = False
        if persona and obj.persona != persona:
            obj.persona = persona
            changed = True
        if source and obj.source != source:
            obj.source = source
            changed = True
        if user_id and (not getattr(obj, "user_id", None) or obj.user_id != int(user_id)):
            try:
                obj.user_id = int(user_id)
                changed = True
            except Exception:
                pass
        if changed:
            obj.save(update_fields=["persona", "source", "updated_at"])
        else:
            # touch updated_at
            obj.updated_at = timezone.now()
            obj.save(update_fields=["updated_at"])
        return obj
    except Exception:
        return None


def log_event_to_django(
    bot_name: str, session_id: str, event: dict[str, Any], *, persona: str = ""
):
    """Persist events into Django models.

    If called from an async context (FastAPI/WS), performs ORM writes in a
    background thread to avoid Django's SynchronousOnlyOperation.
    """

    def _work():
        ConversationSession, Interaction = _safe_import_models()
        if ConversationSession is None or Interaction is None:
            return

        etype = (event or {}).get("type") or "event"
        source = (event or {}).get("source") or "voice"
        # Some callers pass persona via event; otherwise let ensure_session update it later
        persona_in = persona or (event or {}).get("persona") or ""

        # Optional: user id forwarded by the logger
        try:
            django_user_id = event.get("django_user_id") if isinstance(event, dict) else None
        except Exception:
            django_user_id = None

        session = ensure_session(
            bot_name,
            session_id,
            persona=persona_in,
            source=source,
            user_id=django_user_id,
        )
        if not session:
            return

        # Map known event types to Interaction rows
        try:
            if etype == "user_prompt":
                prompt = (event or {}).get("prompt")
                Interaction.objects.create(
                    session=session,
                    role="user",
                    content_type="text",
                    content_text=str(prompt) if prompt is not None else "",
                    persona=session.persona,
                    source=source,
                )
                return

            if etype == "bot_response":
                ctype = (event or {}).get("content_type") or "text"
                if ctype == "audio":
                    Interaction.objects.create(
                        session=session,
                        role="assistant",
                        content_type="audio",
                        bytes_count=int((event or {}).get("bytes") or 0),
                        persona=session.persona,
                        source=source,
                    )
                else:
                    # expect text or dict
                    resp = (event or {}).get("response")
                    text: Optional[str] = None
                    if isinstance(resp, dict):
                        # common shape: {"text": str}
                        t = resp.get("text")
                        if isinstance(t, str):
                            text = t
                        else:
                            # fallback to JSON-ish string
                            try:
                                import json as _json
                                text = _json.dumps(resp, ensure_ascii=False)
                            except Exception:
                                text = str(resp)
                    elif isinstance(resp, (str, bytes)):
                        text = (
                            resp.decode("utf-8", errors="ignore")
                            if isinstance(resp, bytes)
                            else resp
                        )

                    Interaction.objects.create(
                        session=session,
                        role="assistant",
                        content_type="text" if isinstance(text, str) else "other",
                        content_text=text or "",
                        persona=session.persona,
                        source=source,
                    )
                return

            # Other events (retrieved_chunks, diagnostics, etc.)
            # Store as system/diagnostic JSON
            import json as _json

            Interaction.objects.create(
                session=session,
                role="system" if etype != "diagnostic" else "diagnostic",
                content_type="json",
                content_text=_json.dumps(event, ensure_ascii=False),
                persona=session.persona,
                source=source,
            )
        except Exception:
            # Swallow ORM errors to avoid impacting runtime
            return

    # If we're in an async context, offload to a thread to avoid
    # SynchronousOnlyOperation in Django 5. Otherwise, run inline.
    try:
        asyncio.get_running_loop()
        threading.Thread(target=_work, daemon=True).start()
    except RuntimeError:
        # No running loop → safe to run synchronously
        _work()
