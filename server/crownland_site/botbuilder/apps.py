from django.apps import AppConfig


class BotbuilderConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "server.crownland_site.botbuilder"
    verbose_name = "Bot Builder"

    def ready(self):
        try:
            import server.crownland_site.botbuilder.signals  # noqa: F401
        except Exception:
            # Optional; no signals registered yet.
            pass
