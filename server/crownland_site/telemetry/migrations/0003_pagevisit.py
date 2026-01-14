import uuid

import django.conf
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(django.conf.settings.AUTH_USER_MODEL),
        ("telemetry", "0002_batchtestrun"),
    ]

    operations = [
        migrations.CreateModel(
            name="PageVisit",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "token",
                    models.UUIDField(
                        db_index=True, default=uuid.uuid4, editable=False, unique=True
                    ),
                ),
                ("page_path", models.CharField(db_index=True, max_length=512)),
                ("referrer", models.CharField(blank=True, default="", max_length=512)),
                ("bot_name", models.CharField(blank=True, db_index=True, default="", max_length=64)),
                ("persona", models.CharField(blank=True, default="", max_length=64)),
                ("django_session_key", models.CharField(blank=True, default="", max_length=64)),
                ("client_ip", models.CharField(blank=True, default="", max_length=64)),
                ("user_agent", models.TextField(blank=True, default="")),
                (
                    "started_at",
                    models.DateTimeField(db_index=True, default=django.utils.timezone.now),
                ),
                ("ended_at", models.DateTimeField(blank=True, null=True)),
                ("last_seen_at", models.DateTimeField(blank=True, null=True)),
                ("duration_ms", models.BigIntegerField(blank=True, null=True)),
                ("client_dwell_recorded", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "conversation_session",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="page_visits",
                        to="telemetry.conversationsession",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="page_visits",
                        to=django.conf.settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["-started_at", "-id"],
            },
        ),
        migrations.AddIndex(
            model_name="pagevisit",
            index=models.Index(
                fields=["user", "started_at"], name="telemetry_visit_user_started_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="pagevisit",
            index=models.Index(
                fields=["bot_name", "started_at"], name="telemetry_visit_bot_started_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="pagevisit",
            index=models.Index(fields=["page_path"], name="telemetry_visit_page_idx"),
        ),
        migrations.AddIndex(
            model_name="pagevisit",
            index=models.Index(
                fields=["conversation_session"],
                name="telemetry_visit_session_idx",
            ),
        ),
    ]
