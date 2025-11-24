from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Optional

from django.conf import settings
from django.db import models
from django.utils import timezone

from backend.core.paths import ROOT as DEFAULT_ROOT, SYSTEM_MAP as DEFAULT_SYSTEM_MAP

from .services import BotBlueprintSpec, materialize_blueprint, slugify


class BotBlueprintDraft(models.Model):
    """Admin-managed draft used to materialise a new bot blueprint."""

    slug = models.SlugField(
        max_length=80,
        unique=True,
        help_text="Slug for filesystem paths and system_map.yaml (letters, numbers, dash, underscore).",
    )
    display_name = models.CharField(
        max_length=120,
        blank=True,
        help_text="Optional human-readable name shown in the admin list.",
    )
    description = models.TextField(blank=True)
    ws_prefix = models.CharField(
        max_length=120,
        blank=True,
        help_text="WebSocket prefix; defaults to /api/<slug>/ws/",
    )
    unit_name = models.CharField(
        max_length=120,
        blank=True,
        help_text="Systemd unit name; defaults to crownland@<slug>.service.",
    )
    system_prompt = models.TextField(help_text="Full system prompt (Markdown).")
    persona_profile = models.TextField(help_text="Persona profile YAML (persona map incl. allow_web_search, research notices).")
    voice_map = models.TextField(help_text="voice_map.yaml content.")
    embedding_index = models.TextField(help_text="embedding_index.yaml content.")
    embedding_plan = models.TextField(help_text="Embedding plan YAML.")
    bot_profile = models.TextField(
        blank=True,
        help_text="Optional botprofile YAML (capabilities, allow_web_search).",
    )
    anti_austrix_rules = models.TextField(blank=True, help_text="Optional anti-austrix rules YAML.")
    system_overlays = models.TextField(blank=True, help_text="Optional system_overlays.yaml content.")
    create_fallbacks = models.BooleanField(default=True, help_text="Create data/fallbacks/<slug>/")
    create_preloads = models.BooleanField(default=True, help_text="Create data/preloads/<slug>/")
    overwrite_existing = models.BooleanField(
        default=False,
        help_text="Allow overwriting an existing bots/<slug>/ directory and system_map entry.",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    materialized_at = models.DateTimeField(null=True, blank=True)
    last_materialize_status = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ("slug",)
        verbose_name = "Bot Blueprint Draft"
        verbose_name_plural = "Bot Blueprint Drafts"

    def __str__(self) -> str:  # pragma: no cover - admin display
        return self.display_name or self.slug

    def to_spec(self) -> BotBlueprintSpec:
        slug_value = slugify(self.slug)
        ws_prefix = (self.ws_prefix or "").strip() or f"/api/{slug_value}/ws/"
        unit = (self.unit_name or "").strip() or f"crownland@{slug_value}.service"
        return BotBlueprintSpec(
            slug=slug_value,
            system_prompt=self.system_prompt,
            persona_profile=self.persona_profile,
            voice_map=self.voice_map,
            embedding_index=self.embedding_index,
            embedding_plan=self.embedding_plan,
            bot_profile=self.bot_profile or None,
            anti_austrix_rules=self.anti_austrix_rules or None,
            system_overlays=self.system_overlays or None,
            ws_prefix=ws_prefix,
            unit_name=unit,
            status="draft",
            create_fallbacks=self.create_fallbacks,
            create_preloads=self.create_preloads,
            overwrite=self.overwrite_existing,
        )

    def materialize(
        self,
        *,
        base_dir: Optional[Path | str] = None,
        system_map_path: Optional[Path | str] = None,
    ):
        """Write the blueprint to disk and update system_map.yaml."""
        root = Path(base_dir or getattr(settings, "BOTBUILDER_ROOT", DEFAULT_ROOT))
        system_map = Path(system_map_path or getattr(settings, "BOTBUILDER_SYSTEM_MAP", DEFAULT_SYSTEM_MAP))
        spec = self.to_spec()
        result = materialize_blueprint(
            spec,
            base_dir=root,
            system_map_path=system_map,
        )
        self.materialized_at = timezone.now()
        self.last_materialize_status = f"created {result.prompts_dir}"
        self.save(update_fields=["materialized_at", "last_materialize_status", "updated_at"])
        return result

    @property
    def materialized(self) -> bool:
        return bool(self.materialized_at)


__all__ = ["BotBlueprintDraft"]
