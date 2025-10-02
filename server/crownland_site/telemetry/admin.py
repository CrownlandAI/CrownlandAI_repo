from django.contrib import admin
from django.urls import path
from django.utils.html import format_html
from django.utils.timezone import localtime
from django.shortcuts import get_object_or_404, render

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
        "last_user_question_short",
        "last_assistant_reply_short",
        "duration_seconds",
        "created_at",
        "view_timeline_link",
    )
    list_filter = ("bot_name", "persona", "user", "source", "created_at")
    search_fields = ("id", "persona", "bot_name", "user__username", "user__email")
    date_hierarchy = "created_at"

    def last_user_question_short(self, obj: ConversationSession) -> str:
        it = (
            obj.interactions.filter(role="user", content_type="text")
            .order_by("-timestamp", "-id")
            .first()
        )
        if not it or not it.content_text:
            return ""
        s = it.content_text.strip().replace("\n", " ")
        return (s[:60] + "…") if len(s) > 60 else s

    last_user_question_short.short_description = "Last question"

    def last_assistant_reply_short(self, obj: ConversationSession) -> str:
        it = (
            obj.interactions.filter(role="assistant")
            .exclude(content_type="audio")
            .order_by("-timestamp", "-id")
            .first()
        )
        if not it:
            return ""
        txt = (it.content_text or "").strip().replace("\n", " ")
        return (txt[:60] + "…") if len(txt) > 60 else txt

    last_assistant_reply_short.short_description = "Last answer"

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "<uuid:pk>/timeline/",
                self.admin_site.admin_view(self.timeline_view),
                name="telemetry_conversationsession_timeline",
            ),
        ]
        return custom + urls

    def view_timeline_link(self, obj: ConversationSession) -> str:
        return format_html(
            '<a class="button" href="{}">Open Timeline</a>',
            self._timeline_url(obj.id),
        )

    view_timeline_link.short_description = "Timeline"

    def _timeline_url(self, pk) -> str:
        from django.urls import reverse

        return reverse("admin:telemetry_conversationsession_timeline", args=[pk])

    def timeline_view(self, request, pk, *args, **kwargs):
        session = get_object_or_404(ConversationSession, pk=pk)
        # Ascending order for a natural timeline
        interactions_qs = session.interactions.all().order_by("timestamp", "id")

        # Find the most recent retrieved_chunks event
        last_chunks = None
        inter_list = list(interactions_qs)
        for it in reversed(inter_list):
            if it.content_type == "json" and it.content_text:
                try:
                    import json

                    obj = json.loads(it.content_text)
                    if isinstance(obj, dict) and obj.get("type") == "retrieved_chunks":
                        last_chunks = obj.get("chunks")
                        break
                except Exception:
                    continue

        # Build render-friendly entries
        entries = []
        import json as _json
        for it in inter_list:
            e = {
                "timestamp": it.timestamp,
                "role": it.role,
                "type": it.content_type,
                "bytes_count": it.bytes_count,
                "persona": it.persona,
                "source": it.source,
            }
            if it.content_type == "text":
                e["text"] = it.content_text or ""
            elif it.content_type == "json":
                try:
                    obj = _json.loads(it.content_text or "{}")
                except Exception:
                    obj = None
                if isinstance(obj, dict) and obj.get("type") == "retrieved_chunks":
                    e["chunks"] = obj.get("chunks")
                else:
                    try:
                        e["json_pretty"] = _json.dumps(obj if obj is not None else it.content_text, ensure_ascii=False, indent=2)
                    except Exception:
                        e["json_pretty"] = it.content_text or ""
            entries.append(e)

        from django.urls import reverse
        change_url = reverse("admin:telemetry_conversationsession_change", args=[session.id])

        context = {
            **self.admin_site.each_context(request),
            "title": "Conversation Timeline",
            "session": session,
            "entries": entries,
            "last_chunks": last_chunks if isinstance(last_chunks, list) else None,
            "change_url": change_url,
        }
        return render(request, "admin/telemetry/conversation_timeline.html", context)


@admin.register(Interaction)
class InteractionAdmin(admin.ModelAdmin):
    list_display = (
        "timestamp",
        "session",
        "role",
        "content_type",
        "short_preview",
        "persona",
        "source",
        "bytes_count",
        "is_fallback",
    )
    list_filter = ("role", "content_type", "persona", "source", "is_fallback", "timestamp")
    search_fields = ("session__id", "content_text")
    date_hierarchy = "timestamp"

    def short_preview(self, obj: Interaction) -> str:
        if obj.content_type == "audio":
            return f"<audio bytes={obj.bytes_count or 0}>"
        txt = (obj.content_text or "").strip()
        if not txt:
            return ""
        txt = txt.replace("\n", " ")
        return (txt[:60] + "…") if len(txt) > 60 else txt

    short_preview.short_description = "Preview"
