from __future__ import annotations

import uuid as _uuid
from django.db import models
from django.conf import settings


class ConversationSession(models.Model):
    """A logical session for a conversation with The Voice.

    Tracks persona, source and timestamps to compute usage + duration.
    """

    id = models.UUIDField(primary_key=True, default=_uuid.uuid4, editable=False)
    bot_name = models.CharField(max_length=64, default="thevoice", db_index=True)
    persona = models.CharField(max_length=64, blank=True, default="")
    source = models.CharField(max_length=16, blank=True, default="voice")  # voice|text

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    client_ip = models.CharField(max_length=64, blank=True, default="")
    user_agent = models.TextField(blank=True, default="")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="voice_sessions",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["bot_name", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.bot_name} {self.id} ({self.persona or 'neutral'})"

    @property
    def message_count(self) -> int:
        return self.interactions.count()

    @property
    def duration_seconds(self) -> int:
        try:
            return int((self.updated_at - self.created_at).total_seconds())
        except Exception:
            return 0


class Interaction(models.Model):
    ROLE_CHOICES = (
        ("user", "User"),
        ("assistant", "Assistant"),
        ("system", "System"),
        ("diagnostic", "Diagnostic"),
    )

    CONTENT_CHOICES = (
        ("text", "Text"),
        ("audio", "Audio"),
        ("json", "JSON"),
        ("other", "Other"),
    )

    id = models.BigAutoField(primary_key=True)
    session = models.ForeignKey(ConversationSession, related_name="interactions", on_delete=models.CASCADE)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    role = models.CharField(max_length=16, choices=ROLE_CHOICES, default="user", db_index=True)
    content_type = models.CharField(max_length=16, choices=CONTENT_CHOICES, default="text", db_index=True)

    content_text = models.TextField(blank=True, null=True)
    bytes_count = models.IntegerField(blank=True, null=True)
    is_fallback = models.BooleanField(default=False)
    persona = models.CharField(max_length=64, blank=True, default="")
    source = models.CharField(max_length=16, blank=True, default="voice")

    latency_ms = models.IntegerField(blank=True, null=True)

    class Meta:
        ordering = ["-timestamp", "-id"]
        indexes = [
            models.Index(fields=["role", "timestamp"]),
        ]

    def __str__(self) -> str:
        short = (self.content_text or "").replace("\n", " ")[:60]
        return f"{self.timestamp:%Y-%m-%d %H:%M:%S} {self.role}: {short}"
