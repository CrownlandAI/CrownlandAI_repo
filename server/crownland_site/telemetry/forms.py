from __future__ import annotations

from django import forms

from .batch_runner import (
    BatchRunError,
    PERSONA_CHOICES,
    load_questions,
    normalise_personas,
)


class BatchTestForm(forms.Form):
    source_file = forms.CharField(
        required=False,
        label="Questions file",
        initial="test_questions.txt",
        help_text="Absolute or project-relative path to a questions file.",
    )
    inline_questions = forms.CharField(
        required=False,
        label="Inline questions",
        widget=forms.Textarea(attrs={"rows": 6, "placeholder": "One question per line"}),
    )
    personas = forms.MultipleChoiceField(
        label="Personas",
        choices=[(p, p.capitalize()) for p in PERSONA_CHOICES],
        initial=list(PERSONA_CHOICES),
        widget=forms.CheckboxSelectMultiple,
    )
    text_only = forms.BooleanField(
        required=False,
        label="Force text-only",
        initial=True,
        help_text="Adds X-Text-Only header so sessions stay text-only.",
    )

    def clean_personas(self):
        personas = normalise_personas(self.cleaned_data.get("personas", []))
        if not personas:
            raise forms.ValidationError("Select at least one persona.")
        return personas

    def clean(self):
        cleaned = super().clean()
        source = cleaned.get("source_file") or ""
        inline = cleaned.get("inline_questions") or ""
        try:
            questions, source_path, inline_blob = load_questions(source, inline)
        except BatchRunError as exc:
            raise forms.ValidationError(str(exc)) from exc

        if not questions:
            raise forms.ValidationError("Provide at least one question via file or inline text.")

        cleaned["resolved_questions"] = questions
        cleaned["resolved_source_file"] = source_path
        cleaned["resolved_inline"] = inline_blob
        return cleaned

