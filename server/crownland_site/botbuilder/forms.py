from __future__ import annotations

from django import forms

from .models import BotBlueprintDraft


class BotBlueprintDraftForm(forms.ModelForm):
    """Admin form that accepts either file uploads or pasted YAML/Markdown."""

    system_prompt_upload = forms.FileField(required=False, help_text="Optional file upload for the system prompt.")
    persona_profile_upload = forms.FileField(required=False, help_text="Optional upload for persona profile YAML.")
    voice_map_upload = forms.FileField(required=False, help_text="Optional upload for voice_map.yaml.")
    embedding_index_upload = forms.FileField(required=False, help_text="Optional upload for embedding_index.yaml.")
    embedding_plan_upload = forms.FileField(required=False, help_text="Optional upload for embedding plan YAML.")
    bot_profile_upload = forms.FileField(required=False, help_text="Optional upload for botprofile YAML.")
    anti_austrix_upload = forms.FileField(required=False, help_text="Optional upload for anti-austrix rules.")
    system_overlays_upload = forms.FileField(required=False, help_text="Optional upload for system_overlays.yaml.")

    class Meta:
        model = BotBlueprintDraft
        fields = "__all__"
        widgets = {
            "system_prompt": forms.Textarea(attrs={"rows": 8}),
            "persona_profile": forms.Textarea(attrs={"rows": 8}),
            "voice_map": forms.Textarea(attrs={"rows": 4}),
            "embedding_index": forms.Textarea(attrs={"rows": 6}),
            "embedding_plan": forms.Textarea(attrs={"rows": 8}),
            "bot_profile": forms.Textarea(attrs={"rows": 6}),
            "anti_austrix_rules": forms.Textarea(attrs={"rows": 6}),
            "system_overlays": forms.Textarea(attrs={"rows": 6}),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }

    def _apply_upload(self, cleaned_key: str, upload_key: str) -> None:
        upload = self.cleaned_data.get(upload_key)
        if not upload:
            return
        try:
            content = upload.read()
        except Exception:
            return
        if isinstance(content, bytes):
            try:
                content = content.decode("utf-8")
            except Exception:
                content = content.decode("utf-8", errors="ignore")
        if content:
            self.cleaned_data[cleaned_key] = str(content)

    def clean(self):
        cleaned = super().clean()
        uploads = [
            ("system_prompt", "system_prompt_upload"),
            ("persona_profile", "persona_profile_upload"),
            ("voice_map", "voice_map_upload"),
            ("embedding_index", "embedding_index_upload"),
            ("embedding_plan", "embedding_plan_upload"),
            ("bot_profile", "bot_profile_upload"),
            ("anti_austrix_rules", "anti_austrix_upload"),
            ("system_overlays", "system_overlays_upload"),
        ]
        for target, upload_key in uploads:
            self._apply_upload(target, upload_key)

        required = ("system_prompt", "persona_profile", "voice_map", "embedding_index", "embedding_plan")
        for key in required:
            if not (cleaned.get(key) or "").strip():
                self.add_error(key, "Dieses Feld ist erforderlich (Upload oder Text).")
        return cleaned
