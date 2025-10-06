import threading
from collections import deque
from pathlib import Path

from django.contrib import admin, messages
from django.db import close_old_connections, transaction
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import path
from django.utils.html import format_html
from django.utils import timezone
from django.utils.timezone import localtime

from .batch_runner import BatchRunError, execute_batch
from .forms import BatchTestForm
from .models import BatchTestRun, ConversationSession, Interaction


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


@admin.register(BatchTestRun)
class BatchTestRunAdmin(admin.ModelAdmin):
    change_list_template = "admin/telemetry/batch_tests.html"
    date_hierarchy = "created_at"
    list_display = ("id", "created_at", "status", "question_count")
    ordering = ("-created_at", "-id")

    def has_add_permission(self, request):  # pragma: no cover - admin guard
        return False

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "tail/<int:pk>/",
                self.admin_site.admin_view(self.tail_view),
                name="telemetry_batchtestrun_tail",
            ),
            path(
                "session-log/<int:pk>/",
                self.admin_site.admin_view(self.session_log_view),
                name="telemetry_batchtestrun_session",
            ),
        ]
        return custom + urls

    def changelist_view(self, request, extra_context=None):
        form = BatchTestForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            cleaned = form.cleaned_data
            run = BatchTestRun.objects.create(
                personas=cleaned["personas"],
                text_only=bool(cleaned.get("text_only")),
                source_file=cleaned.get("resolved_source_file", ""),
                inline_questions=cleaned.get("resolved_inline", ""),
                question_count=len(cleaned["resolved_questions"]) * len(cleaned["personas"]),
                triggered_by=request.user if request.user.is_authenticated else None,
            )
            self._start_async_run(
                run_id=run.id,
                personas=cleaned["personas"],
                questions=cleaned["resolved_questions"],
                text_only=bool(cleaned.get("text_only")),
                source_file=cleaned.get("resolved_source_file", ""),
                inline_blob=cleaned.get("resolved_inline", ""),
                user_id=request.user.pk if request.user.is_authenticated else None,
            )
            messages.success(request, f"Batch run #{run.id} started in the background.")
            return HttpResponseRedirect(request.get_full_path())
        elif request.method == "POST" and not form.is_valid():
            messages.error(request, "Please fix the errors below to start a batch run.")

        recent_runs = BatchTestRun.objects.all()[:20]
        context = {
            "form": form,
            "recent_runs": recent_runs,
            "title": "Batch Tests",
        }
        return super().changelist_view(request, extra_context=context)

    def _start_async_run(
        self,
        *,
        run_id: int,
        personas: list[str],
        questions: list[str],
        text_only: bool,
        source_file: str,
        inline_blob: str,
        user_id: int | None,
    ) -> None:
        def worker():
            close_old_connections()
            try:
                run = BatchTestRun.objects.get(pk=run_id)
            except BatchTestRun.DoesNotExist:  # pragma: no cover - defensive
                return
            try:
                execute_batch(
                    personas=personas,
                    questions=questions,
                    text_only=text_only,
                    source_file=source_file,
                    inline_blob=inline_blob,
                    run=run,
                    triggered_by_id=user_id,
                )
            except BatchRunError as exc:
                self._ensure_failed_state(run, str(exc))
            except Exception as exc:  # pragma: no cover - defensive
                self._ensure_failed_state(run, str(exc))
            finally:
                close_old_connections()

        threading.Thread(target=worker, name=f"batch-run-{run_id}", daemon=True).start()

    def _ensure_failed_state(self, run: BatchTestRun, error: str) -> None:
        run.refresh_from_db()
        if run.status == BatchTestRun.STATUS_FAILED:
            return
        finished = timezone.now()
        with transaction.atomic():
            run.status = BatchTestRun.STATUS_FAILED
            run.finished_at = finished
            if run.started_at:
                run.duration_seconds = (finished - run.started_at).total_seconds()
            run.error_message = error
            run.save(update_fields=[
                "status",
                "finished_at",
                "duration_seconds",
                "error_message",
            ])

    def tail_view(self, request, pk):
        run = get_object_or_404(BatchTestRun, pk=pk)
        if not run.result_file:
            raise Http404("No result file available")
        path = Path(run.result_file)
        if not path.exists():
            raise Http404("Result file not found")

        try:
            limit = int(request.GET.get("n", 40))
        except ValueError:
            limit = 40
        lines = self._tail_lines(path, max(limit, 1))

        context = {
            **self.admin_site.each_context(request),
            "title": f"Batch Run #{run.id} Tail",
            "run": run,
            "lines": lines,
            "path": path,
        }
        return render(request, "admin/telemetry/batch_tail.html", context)

    def session_log_view(self, request, pk):
        run = get_object_or_404(BatchTestRun, pk=pk)
        if not run.session_log_path:
            raise Http404("No session log recorded")
        path = Path(run.session_log_path)
        if not path.exists():
            raise Http404("Session log not found")

        try:
            limit = int(request.GET.get("n", 120))
        except ValueError:
            limit = 120
        lines = self._tail_lines(path, max(limit, 1))

        context = {
            **self.admin_site.each_context(request),
            "title": f"Session Log for #{run.id}",
            "run": run,
            "lines": lines,
            "path": path,
        }
        return render(request, "admin/telemetry/batch_session_log.html", context)

    @staticmethod
    def _tail_lines(path: Path, limit: int) -> list[str]:
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                dq = deque(handle, maxlen=limit)
        except OSError:
            return []
        return [line.rstrip("\n") for line in dq]
