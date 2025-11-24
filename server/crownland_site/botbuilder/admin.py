from __future__ import annotations

from django.contrib import admin, messages
from django.utils.safestring import mark_safe

from .forms import BotBlueprintDraftForm
from .models import BotBlueprintDraft


@admin.register(BotBlueprintDraft)
class BotBlueprintDraftAdmin(admin.ModelAdmin):
    form = BotBlueprintDraftForm
    list_display = ("slug", "display_name", "materialized_at", "overwrite_existing")
    search_fields = ("slug", "display_name")
    readonly_fields = ("materialized_at", "last_materialize_status")
    fieldsets = (
        (
            "Schritt 1: Basisdaten",
            {
                "fields": ("slug", "display_name", "description", "ws_prefix", "unit_name", "notes"),
                "description": "Slug und Routing definieren; WS-Prefix und systemd-Unit können leer bleiben.",
            },
        ),
        (
            "Schritt 2: Persona-Definition",
            {
                "fields": (
                    "persona_profile",
                    "persona_profile_upload",
                    "bot_profile",
                    "bot_profile_upload",
                ),
                "description": "Persona-Profile (inkl. allow_web_search, Notices) und optionales botprofile.yaml.",
            },
        ),
        (
            "Schritt 3: Prompt & Overlays",
            {
                "fields": (
                    "system_prompt",
                    "system_prompt_upload",
                    "system_overlays",
                    "system_overlays_upload",
                    "anti_austrix_rules",
                    "anti_austrix_upload",
                )
            },
        ),
        (
            "Schritt 4: Embeddings & Stimmen",
            {
                "fields": (
                    "voice_map",
                    "voice_map_upload",
                    "embedding_index",
                    "embedding_index_upload",
                    "embedding_plan",
                    "embedding_plan_upload",
                ),
            },
        ),
        (
            "Schritt 5: Artefakte & Output",
            {
                "fields": (
                    "create_fallbacks",
                    "create_preloads",
                    "overwrite_existing",
                    "materialized_at",
                    "last_materialize_status",
                ),
                "description": "Schreibt bots/<slug> + env/system_map.yaml; Fallback-/Preload-Ordner werden angelegt.",
            },
        ),
    )
    actions = ["materialize_blueprint"]

    def materialize_blueprint(self, request, queryset):
        for draft in queryset:
            try:
                result = draft.materialize()
            except Exception as exc:  # pragma: no cover - admin path
                self.message_user(
                    request,
                    f"❌ {draft.slug}: {exc}",
                    level=messages.ERROR,
                )
                continue
            self.message_user(
                request,
                mark_safe(
                    f"✅ {draft.slug} geschrieben unter <code>{result.prompts_dir}</code> "
                    f"und in <code>{result.system_map_path}</code> registriert."
                ),
                level=messages.SUCCESS,
            )

    materialize_blueprint.short_description = "Blueprint materialisieren (Dateien + system_map.yaml)"
