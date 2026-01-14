from __future__ import annotations

import time
from typing import Iterable

from django.conf import settings
from django.utils import timezone
from django.utils.deprecation import MiddlewareMixin

from .models import PageVisit


class VisitTrackingMiddleware(MiddlewareMixin):
    """
    Records authenticated HTML visits so we can attribute dwell time to bots/personas.

    This is a server-side fallback: when JS is disabled we still capture a short
    duration based on the request runtime. Real dwell time is patched in by the
    heartbeat endpoint from the client.
    """

    HTML_ACCEPT_HINT = "text/html"
    _EXCLUDED_PREFIXES = (
        "/admin",
        "/static",
        "/metrics",
        "/health",
        "/favicon.ico",
        "/robots.txt",
        "/telemetry/visit/heartbeat",
        "/api/",
    )
    _TRACKED_PREFIXES = ("/", "/app/", "/neurotrust", "/about/")

    def process_request(self, request):  # type: ignore[override]
        if not getattr(settings, "TRACK_PAGE_VISITS", False):
            return None
        if request.method != "GET":
            return None
        path = request.path or ""
        if self._is_excluded(path):
            return None
        if not self._is_tracked_path(path):
            return None
        if not self._accepts_html(request):
            return None

        request._visit_start_monotonic = time.perf_counter()

        try:
            if not getattr(request, "session", None):
                return None
            if not request.session.session_key:
                request.session.save()
        except Exception:
            return None

        try:
            visit = PageVisit.objects.create(
                user=request.user if getattr(request, "user", None) and request.user.is_authenticated else None,
                page_path=path[:512],
                referrer=str(request.META.get("HTTP_REFERER", "") or "")[:512],
                bot_name=self._resolve_bot_slug(request),
                persona=self._resolve_persona(request),
                django_session_key=request.session.session_key or "",
                client_ip=self._client_ip(request),
                user_agent=str(request.META.get("HTTP_USER_AGENT", "") or "")[:2048],
                started_at=timezone.now(),
                last_seen_at=timezone.now(),
            )
        except Exception:
            return None

        request.visit_id = visit.token  # for templates
        request.visit_token = str(visit.token)
        request.visit_started_at = visit.started_at
        request.visit_page_path = visit.page_path
        request._page_visit_pk = visit.pk
        return None

    def process_response(self, request, response):  # type: ignore[override]
        visit_pk = getattr(request, "_page_visit_pk", None)
        if visit_pk:
            elapsed_ms = None
            try:
                t0 = getattr(request, "_visit_start_monotonic", None)
                if t0 is not None:
                    elapsed_ms = int((time.perf_counter() - float(t0)) * 1000)
            except Exception:
                elapsed_ms = None
            now = timezone.now()
            try:
                PageVisit.objects.filter(pk=visit_pk, client_dwell_recorded=False).update(
                    ended_at=now,
                    last_seen_at=now,
                    duration_ms=elapsed_ms,
                )
            except Exception:
                pass
            try:
                token = getattr(request, "visit_token", None)
                if token:
                    response["X-Visit-ID"] = str(token)
            except Exception:
                pass
        return response

    def _is_excluded(self, path: str) -> bool:
        normalized = path or ""
        for prefix in self._EXCLUDED_PREFIXES:
            if normalized.startswith(prefix):
                return True
        static_url = getattr(settings, "STATIC_URL", "") or ""
        media_url = getattr(settings, "MEDIA_URL", "") or ""
        if static_url and static_url != "/" and normalized.startswith(static_url):
            return True
        if media_url and media_url != "/" and normalized.startswith(media_url):
            return True
        return False

    def _is_tracked_path(self, path: str) -> bool:
        for prefix in self._TRACKED_PREFIXES:
            if path.startswith(prefix):
                return True
        return False

    def _accepts_html(self, request) -> bool:
        accept = request.META.get("HTTP_ACCEPT", "") or ""
        return self.HTML_ACCEPT_HINT in accept

    def _resolve_bot_slug(self, request) -> str:
        for key in ("bot", "bot_slug", "bot_name"):
            val = request.GET.get(key)
            if val:
                return str(val).strip()[:64]
        # Infer from path segments
        parts: Iterable[str] = (request.path or "").strip("/").split("/")
        for part in parts:
            if part.lower() in {"thevoice", "polaris", "neurotrust"}:
                return part.lower()
        return ""

    def _resolve_persona(self, request) -> str:
        persona = request.GET.get("persona") or request.GET.get("voice_persona") or ""
        return str(persona).strip()[:64]

    def _client_ip(self, request) -> str:
        headers = request.META or {}
        forwarded = headers.get("HTTP_X_FORWARDED_FOR") or headers.get("HTTP_CF_CONNECTING_IP")
        if forwarded:
            return str(forwarded).split(",")[0].strip()[:64]
        direct = headers.get("REMOTE_ADDR") or ""
        return str(direct).strip()[:64]
