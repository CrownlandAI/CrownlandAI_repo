from django.contrib import admin
from .models import ConversationSession, Interaction


@admin.register(ConversationSession)
class ConversationSessionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "bot_name",
        "persona",
        "user",
        "source",
        "message_count",
        "duration_seconds",
        "created_at",
        "updated_at",
    )
    list_filter = ("bot_name", "persona", "user", "source", "created_at")
    search_fields = ("id", "persona", "bot_name", "user__username", "user__email")
    date_hierarchy = "created_at"


@admin.register(Interaction)
class InteractionAdmin(admin.ModelAdmin):
    list_display = (
        "timestamp",
        "session",
        "role",
        "content_type",
        "persona",
        "source",
        "bytes_count",
        "is_fallback",
    )
    list_filter = ("role", "content_type", "persona", "source", "is_fallback", "timestamp")
    search_fields = ("session__id", "content_text")
    date_hierarchy = "timestamp"
