from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from server.crownland_site.telemetry.models import PageVisit


class Command(BaseCommand):
    help = "Purge expired PageVisit rows based on VISIT_RETENTION_DAYS."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            help="Optional override for retention in days (defaults to VISIT_RETENTION_DAYS).",
        )

    def handle(self, *args, **options):
        retention_days = options.get("days") or getattr(settings, "VISIT_RETENTION_DAYS", 30)
        try:
            retention_days = int(retention_days)
        except Exception:
            retention_days = 30
        cutoff = timezone.now() - timedelta(days=max(retention_days, 1))

        qs = PageVisit.objects.filter(started_at__lt=cutoff)
        count = qs.count()
        qs.delete()

        self.stdout.write(
            self.style.SUCCESS(
                f"Deleted {count} PageVisit rows older than {retention_days} days (cutoff={cutoff.isoformat()})."
            )
        )
