from __future__ import annotations

import typing as _t


def _setup_django():
    try:
        import django  # type: ignore
        from django.apps import apps  # type: ignore
        if not apps.ready:
            try:
                django.setup()
            except Exception:
                pass
    except Exception:
        pass


def get_user_id_from_session_key(session_key: str) -> _t.Optional[int]:
    """Resolve Django user id from a session key. Returns None if invalid.

    Safe to call from FastAPI context; no exception leaks.
    """
    if not session_key:
        return None
    try:
        _setup_django()
        from django.contrib.sessions.models import Session  # type: ignore
        s = Session.objects.filter(session_key=session_key).first()
        if not s:
            return None
        data = s.get_decoded() or {}
        uid = data.get("_auth_user_id")
        if not uid:
            return None
        try:
            return int(uid)
        except Exception:
            return None
    except Exception:
        return None


def get_user_id_from_request(request) -> _t.Optional[int]:
    """Extract and validate Django user id from FastAPI Request cookies."""
    try:
        _setup_django()
        from django.conf import settings  # type: ignore
        name = getattr(settings, "SESSION_COOKIE_NAME", "sessionid")
    except Exception:
        name = "sessionid"

    try:
        sk = request.cookies.get(name) if hasattr(request, "cookies") else None
    except Exception:
        sk = None
    return get_user_id_from_session_key(sk or "")


def get_user_id_from_websocket(ws) -> _t.Optional[int]:
    """Extract and validate Django user id from WebSocket Cookie header."""
    try:
        _setup_django()
        from django.conf import settings  # type: ignore
        name = getattr(settings, "SESSION_COOKIE_NAME", "sessionid")
    except Exception:
        name = "sessionid"

    cookie_header = None
    try:
        cookie_header = ws.headers.get("cookie") if hasattr(ws, "headers") else None
    except Exception:
        cookie_header = None
    if not cookie_header:
        return None
    try:
        from http.cookies import SimpleCookie
        c = SimpleCookie()
        c.load(cookie_header)
        if name in c:
            sk = c[name].value
            return get_user_id_from_session_key(sk)
    except Exception:
        return None
    return None

