from django.db import migrations, models
import django.conf
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("telemetry", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="BatchTestRun",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("running", "Running"),
                            ("success", "Success"),
                            ("failed", "Failed"),
                            ("aborted", "Aborted"),
                        ],
                        db_index=True,
                        default="pending",
                        max_length=16,
                    ),
                ),
                ("personas", models.JSONField(blank=True, default=list)),
                ("question_count", models.PositiveIntegerField(default=0)),
                ("text_only", models.BooleanField(default=True)),
                ("source_file", models.CharField(blank=True, default="", max_length=512)),
                ("inline_questions", models.TextField(blank=True, default="")),
                ("result_file", models.CharField(blank=True, default="", max_length=512)),
                ("session_log_path", models.CharField(blank=True, default="", max_length=512)),
                ("last_session_id", models.CharField(blank=True, default="", max_length=64)),
                ("duration_seconds", models.FloatField(blank=True, null=True)),
                ("error_message", models.TextField(blank=True, default="")),
                (
                    "triggered_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="batch_test_runs",
                        to=django.conf.settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at", "-id"],
            },
        ),
        migrations.AddIndex(
            model_name="batchtestrun",
            index=models.Index(fields=["status", "created_at"], name="telemetry_btr_status_created_idx"),
        ),
    ]
