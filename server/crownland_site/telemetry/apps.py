from django.apps import AppConfig


class TelemetryConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "server.crownland_site.telemetry"
    verbose_name = "Telemetry / Conversations"

