from __future__ import annotations

import uuid as _uuid
from django.db import models
from django.conf import settings
from django.utils import timezone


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


class PageVisit(models.Model):
    """Tracks authenticated page visits for the web UI (per user/session)."""

    id = models.BigAutoField(primary_key=True)
    token = models.UUIDField(default=_uuid.uuid4, unique=True, editable=False, db_index=True)

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="page_visits",
    )
    conversation_session = models.ForeignKey(
        ConversationSession,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="page_visits",
    )

    page_path = models.CharField(max_length=512, db_index=True)
    referrer = models.CharField(max_length=512, blank=True, default="")
    bot_name = models.CharField(max_length=64, blank=True, default="", db_index=True)
    persona = models.CharField(max_length=64, blank=True, default="")
    django_session_key = models.CharField(max_length=64, blank=True, default="")
    client_ip = models.CharField(max_length=64, blank=True, default="")
    user_agent = models.TextField(blank=True, default="")

    started_at = models.DateTimeField(default=timezone.now, db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    duration_ms = models.BigIntegerField(null=True, blank=True)
    client_dwell_recorded = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-started_at", "-id"]
        indexes = [
            models.Index(fields=["user", "started_at"]),
            models.Index(fields=["bot_name", "started_at"]),
            models.Index(fields=["page_path"]),
            models.Index(fields=["conversation_session"]),
        ]

    def __str__(self) -> str:
        return f"{self.page_path} ({self.bot_name or 'bot?'} @ {self.started_at:%Y-%m-%d %H:%M:%S})"

    @property
    def duration_seconds(self) -> float | None:
        if self.duration_ms is not None:
            try:
                return round(float(self.duration_ms) / 1000.0, 2)
            except Exception:
                return None
        if self.started_at and (self.ended_at or self.last_seen_at):
            end = self.ended_at or self.last_seen_at
            try:
                return (end - self.started_at).total_seconds()
            except Exception:
                return None
        return None


class BatchTestRun(models.Model):
    STATUS_PENDING = "pending"
    STATUS_RUNNING = "running"
    STATUS_SUCCESS = "success"
    STATUS_FAILED = "failed"
    STATUS_ABORTED = "aborted"

    STATUS_CHOICES = (
        (STATUS_PENDING, "Pending"),
        (STATUS_RUNNING, "Running"),
        (STATUS_SUCCESS, "Success"),
        (STATUS_FAILED, "Failed"),
        (STATUS_ABORTED, "Aborted"),
    )

    id = models.BigAutoField(primary_key=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    personas = models.JSONField(default=list, blank=True)
    question_count = models.PositiveIntegerField(default=0)
    text_only = models.BooleanField(default=True)

    source_file = models.CharField(max_length=512, blank=True, default="")
    inline_questions = models.TextField(blank=True, default="")

    result_file = models.CharField(max_length=512, blank=True, default="")
    session_log_path = models.CharField(max_length=512, blank=True, default="")
    last_session_id = models.CharField(max_length=64, blank=True, default="")

    duration_seconds = models.FloatField(null=True, blank=True)
    error_message = models.TextField(blank=True, default="")

    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="batch_test_runs",
    )

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["status", "created_at"]),
        ]

    def __str__(self) -> str:
        personas = ", ".join(self.display_personas)
        return f"BatchRun #{self.id} ({personas or 'n/a'})"

    @property
    def display_personas(self) -> list[str]:
        items = self.personas if isinstance(self.personas, (list, tuple)) else []
        return [str(p).capitalize() for p in items]

    @property
    def duration(self) -> float | None:
        if self.duration_seconds is not None:
            return self.duration_seconds
        if self.started_at and self.finished_at:
            return (self.finished_at - self.started_at).total_seconds()
        if self.started_at and self.status == self.STATUS_RUNNING:
            return (timezone.now() - self.started_at).total_seconds()
        return None
