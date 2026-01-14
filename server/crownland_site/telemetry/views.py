from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponseNotAllowed, JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import ConversationSession, PageVisit


def _parse_body(request: HttpRequest) -> Dict[str, Any]:
    if request.body:
        try:
            return json.loads(request.body.decode("utf-8"))
        except Exception:
            pass
    if request.POST:
        try:
            return request.POST.dict()
        except Exception:
            return {}
    return {}


def _parse_timestamp(value: Any):
    if not value:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except Exception:
            return None
    if isinstance(value, str):
        ts = parse_datetime(value)
        if ts:
            if timezone.is_naive(ts):
                return timezone.make_aware(ts, timezone.utc)
            return ts
    return None


@csrf_exempt
@login_required(login_url="/accounts/login/")
@require_POST
def visit_heartbeat(request: HttpRequest):
    if not getattr(settings, "TRACK_PAGE_VISITS", False):
        return JsonResponse({"error": "tracking_disabled"}, status=503)

    payload = _parse_body(request)
    token = payload.get("visit_id") or payload.get("visit_token")
    visit = None
    if token:
        try:
            visit = PageVisit.objects.filter(token=token).first()
        except Exception:
            visit = None

    if visit.user_id and request.user.is_authenticated and visit.user_id != request.user.id:
        return JsonResponse({"error": "forbidden"}, status=403)
    if request.user.is_authenticated and visit and not visit.user_id:
        visit.user = request.user
    if not visit:
        # Fallback: create a visit if none exists (e.g., middleware bypassed)
        visit = PageVisit.objects.create(
            user=request.user if request.user.is_authenticated else None,
            page_path=str(payload.get("page") or payload.get("page_path") or request.path or "/")[:512],
            referrer=str(request.META.get("HTTP_REFERER", "") or "")[:512],
            bot_name="",
            persona="",
            django_session_key=getattr(request, "session", None).session_key if getattr(request, "session", None) else "",
            client_ip=str(request.META.get("REMOTE_ADDR", "") or "")[:64],
            user_agent=str(request.META.get("HTTP_USER_AGENT", "") or "")[:2048],
            started_at=_parse_timestamp(payload.get("started_at")) or timezone.now(),
            last_seen_at=timezone.now(),
            client_dwell_recorded=False,
        )

    bot_slug = payload.get("bot_slug") or payload.get("bot") or payload.get("bot_name")
    if bot_slug:
        visit.bot_name = str(bot_slug).strip()[:64]

    persona = payload.get("persona") or payload.get("voice_persona")
    if persona:
        visit.persona = str(persona).strip()[:64]

    page = payload.get("page") or payload.get("page_path")
    if page:
        visit.page_path = str(page).strip()[:512]

    started_at = _parse_timestamp(payload.get("started_at"))
    if started_at and (not visit.started_at or started_at < visit.started_at):
        visit.started_at = started_at

    last_seen = _parse_timestamp(payload.get("last_seen_at")) or timezone.now()
    visit.last_seen_at = last_seen
    visit.ended_at = last_seen

    duration_ms = payload.get("duration_ms")
    if isinstance(duration_ms, (int, float)):
        visit.duration_ms = int(duration_ms)
    elif visit.started_at and visit.last_seen_at:
        try:
            visit.duration_ms = int((visit.last_seen_at - visit.started_at).total_seconds() * 1000)
        except Exception:
            visit.duration_ms = None

    conv_sid = payload.get("conversation_session_id") or payload.get("sid")
    if conv_sid:
        try:
            session = ConversationSession.objects.filter(id=conv_sid).first()
            if session:
                visit.conversation_session = session
        except Exception:
            pass

    visit.client_dwell_recorded = True
    visit.save(
        update_fields=[
            "bot_name",
            "persona",
            "page_path",
            "started_at",
            "last_seen_at",
            "ended_at",
            "duration_ms",
            "conversation_session",
            "client_dwell_recorded",
            "user",
        ]
    )
    return JsonResponse(
        {
            "status": "ok",
            "visit_id": str(visit.token),
            "duration_ms": visit.duration_ms,
            "persona": visit.persona,
            "bot_name": visit.bot_name,
            "conversation_session_id": str(visit.conversation_session_id) if visit.conversation_session_id else None,
        }
    )
