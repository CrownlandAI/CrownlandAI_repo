from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from tests.helpers.django_utils import setup_django


def test_admin_changelist_and_summary_export():
    setup_django()
    from server.crownland_site.telemetry.models import PageVisit
    User = get_user_model()
    User.objects.all().delete()
    PageVisit.objects.all().delete()
    admin_user = User.objects.create_superuser("admin", "admin@example.com", "pwd12345")
    client = Client()
    client.force_login(admin_user)

    now = timezone.now()
    PageVisit.objects.create(
        user=admin_user,
        page_path="/",
        bot_name="thevoice",
        persona="altman",
        started_at=now,
        duration_ms=5000,
        client_dwell_recorded=True,
    )
    PageVisit.objects.create(
        user=admin_user,
        page_path="/neurotrust",
        bot_name="polaris",
        persona="polaris",
        started_at=now - timedelta(days=1),
        duration_ms=2500,
        client_dwell_recorded=True,
    )

    changelist = client.get(reverse("admin:telemetry_pagevisit_changelist"))
    assert changelist.status_code == 200
    assert b"Visit summary" in changelist.content

    summary = client.get(reverse("admin:telemetry_pagevisit_summary"))
    assert summary.status_code == 200
    content = summary.content.decode("utf-8")
    assert "Top pages" in content
    assert "thevoice" in content or "polaris" in content

    csv_resp = client.get(reverse("admin:telemetry_pagevisit_summary") + "?format=csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers.get("Content-Type", "")
    csv_text = csv_resp.content.decode("utf-8")
    assert "thevoice" in csv_text
