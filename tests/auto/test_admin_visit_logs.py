from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from tests.helpers.django_utils import setup_django


def test_middleware_creates_visit_and_heartbeat_updates_fields():
    setup_django()
    from server.crownland_site.telemetry.models import ConversationSession, PageVisit
    from django.conf import settings

    User = get_user_model()
    User.objects.all().delete()
    PageVisit.objects.all().delete()
    ConversationSession.objects.all().delete()
    assert "server.crownland_site.telemetry.middleware.VisitTrackingMiddleware" in settings.MIDDLEWARE
    assert settings.TRACK_PAGE_VISITS is True
    assert settings.STATIC_URL.startswith("/static")
    user = User.objects.create_user(username="visituser", password="secret")
    client = Client()
    client.force_login(user)

    resp = client.get("/", HTTP_ACCEPT="text/html", HTTP_HOST="localhost")
    assert resp.status_code == 200
    req = resp.wsgi_request
    accept_header = req.META.get("HTTP_ACCEPT", "")
    assert "text/html" in accept_header
    assert getattr(req, "session", None) is not None
    assert req.session.session_key
    assert getattr(req, "user", None) is not None and req.user.is_authenticated
    assert req.path == "/"
    assert resp.headers.get("X-Visit-ID") is not None

    visit = PageVisit.objects.first()
    assert visit is not None
    assert visit.user_id == user.id
    assert visit.page_path == "/"
    assert visit.client_dwell_recorded is False

    session = ConversationSession.objects.create(bot_name="thevoice", persona="altman", source="voice")
    payload = {
        "visit_id": str(visit.token),
        "duration_ms": 12345,
        "persona": "altman",
        "bot_slug": "thevoice",
        "conversation_session_id": str(session.id),
        "last_seen_at": "2024-01-01T00:00:00Z",
    }
    hb = client.post(reverse("telemetry_visit_heartbeat"), data=payload, content_type="application/json")
    assert hb.status_code == 200

    visit.refresh_from_db()
    assert visit.client_dwell_recorded is True
    assert visit.duration_ms == 12345
    assert str(visit.conversation_session_id) == str(session.id)
    assert visit.persona == "altman"
