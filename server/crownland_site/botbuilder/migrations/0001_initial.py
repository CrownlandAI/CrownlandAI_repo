# Generated manually because the dev container lacks Django tooling in this run.
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="BotBlueprintDraft",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("slug", models.SlugField(help_text="Slug for filesystem paths and system_map.yaml (letters, numbers, dash, underscore).", max_length=80, unique=True)),
                ("display_name", models.CharField(blank=True, help_text="Optional human-readable name shown in the admin list.", max_length=120)),
                ("description", models.TextField(blank=True)),
                ("ws_prefix", models.CharField(blank=True, help_text="WebSocket prefix; defaults to /api/<slug>/ws/", max_length=120)),
                ("unit_name", models.CharField(blank=True, help_text="Systemd unit name; defaults to crownland@<slug>.service.", max_length=120)),
                ("system_prompt", models.TextField(help_text="Full system prompt (Markdown).")),
                ("persona_profile", models.TextField(help_text="Persona profile YAML (persona map incl. allow_web_search, research notices).")),
                ("voice_map", models.TextField(help_text="voice_map.yaml content.")),
                ("embedding_index", models.TextField(help_text="embedding_index.yaml content.")),
                ("embedding_plan", models.TextField(help_text="Embedding plan YAML.")),
                ("bot_profile", models.TextField(blank=True, help_text="Optional botprofile YAML (capabilities, allow_web_search).")),
                ("anti_austrix_rules", models.TextField(blank=True, help_text="Optional anti-austrix rules YAML.")),
                ("system_overlays", models.TextField(blank=True, help_text="Optional system_overlays.yaml content.")),
                ("create_fallbacks", models.BooleanField(default=True, help_text="Create data/fallbacks/<slug>/")),
                ("create_preloads", models.BooleanField(default=True, help_text="Create data/preloads/<slug>/")),
                ("overwrite_existing", models.BooleanField(default=False, help_text="Allow overwriting an existing bots/<slug>/ directory and system_map entry.")),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("materialized_at", models.DateTimeField(blank=True, null=True)),
                ("last_materialize_status", models.CharField(blank=True, max_length=255)),
            ],
            options={
                "verbose_name": "Bot Blueprint Draft",
                "verbose_name_plural": "Bot Blueprint Drafts",
                "ordering": ("slug",),
            },
        ),
    ]
