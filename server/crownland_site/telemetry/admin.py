import os
import re
import csv
import threading
from collections import deque
from pathlib import Path

from django.contrib import admin, messages
from django.db import close_old_connections, transaction
from django.db.models import Count, Sum
from django.db.models.functions import Coalesce
from django.http import (
    Http404,
    HttpResponse,
    HttpResponseRedirect,
    HttpResponseNotAllowed,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, render
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils import timezone
from django.utils.timezone import localtime

from .batch_runner import BatchRunError, execute_batch, is_cancel_requested, request_cancel
from .forms import BatchTestForm
from .models import BatchTestRun, ConversationSession, Interaction, PageVisit


@admin.register(ConversationSession)
class ConversationSessionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "bot_name",
        "persona",
        "user",
        "source",
        "message_count",
        "page_visits_link",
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

    def page_visits_link(self, obj: ConversationSession) -> str:
        base = reverse("admin:telemetry_pagevisit_changelist")
        return format_html(
            '<a href="{}?conversation_session__id__exact={}">Visits</a>',
            base,
            obj.id,
        )

    page_visits_link.short_description = "Page visits"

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
                if isinstance(obj, dict):
                    obj_type = obj.get("type")
                    if obj_type == "retrieved_chunks":
                        e["chunks"] = obj.get("chunks")
                    elif obj_type == "llm_call":
                        e["llm_call"] = {
                            "model": obj.get("model"),
                            "temperature": obj.get("temperature"),
                            "max_tokens": obj.get("max_tokens"),
                            "reasoning_effort": obj.get("reasoning_effort"),
                            "stream": obj.get("stream"),
                            "system": obj.get("system"),
                            "user_prompt": obj.get("user_prompt") or obj.get("user_prompt_preview"),
                            "prompt_chars": obj.get("prompt_chars"),
                        }
                    try:
                        e["json_pretty"] = _json.dumps(obj, ensure_ascii=False, indent=2)
                    except Exception:
                        e["json_pretty"] = it.content_text or ""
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


@admin.register(PageVisit)
class PageVisitAdmin(admin.ModelAdmin):
    change_list_template = "admin/telemetry/pagevisit_change_list.html"
    list_display = (
        "page_path",
        "user",
        "bot_name",
        "persona",
        "started_at",
        "duration_display",
        "conversation_link",
        "client_ip",
        "user_agent_preview",
        "client_dwell_recorded",
    )
    list_filter = ("bot_name", "persona", "client_dwell_recorded", "started_at")
    search_fields = (
        "page_path",
        "user__username",
        "user__email",
        "user_agent",
        "conversation_session__id",
        "token",
    )
    ordering = ("-started_at",)
    date_hierarchy = "started_at"

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["summary_url"] = reverse("admin:telemetry_pagevisit_summary")
        return super().changelist_view(request, extra_context=extra_context)

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "summary/",
                self.admin_site.admin_view(self.summary_view),
                name="telemetry_pagevisit_summary",
            ),
        ]
        return custom + urls

    def summary_view(self, request):
        qs = PageVisit.objects.all()
        # Aggregate per user/bot for quick visibility
        aggregates = (
            qs.values("user__username", "bot_name")
            .annotate(
                visits=Count("id"),
                total_ms=Coalesce(Sum("duration_ms"), 0),
            )
            .order_by("-visits")[:100]
        )
        top_pages = (
            qs.values("page_path")
            .annotate(visits=Count("id"), total_ms=Coalesce(Sum("duration_ms"), 0))
            .order_by("-visits")[:50]
        )
        top_bots = (
            qs.values("bot_name")
            .annotate(visits=Count("id"), total_ms=Coalesce(Sum("duration_ms"), 0))
            .order_by("-visits")[:25]
        )
        csv_url = f"{request.path}?format=csv"

        if request.GET.get("format") == "csv":
            return self._render_csv(aggregates)

        context = {
            **self.admin_site.each_context(request),
            "title": "Page visit summary",
            "aggregates": aggregates,
            "top_pages": top_pages,
            "top_bots": top_bots,
            "request": request,
            "csv_url": csv_url,
        }
        return render(request, "admin/telemetry/pagevisit_summary.html", context)

    def _render_csv(self, aggregates):
        resp = HttpResponse(content_type="text/csv")
        resp["Content-Disposition"] = 'attachment; filename="pagevisit_summary.csv"'
        writer = csv.writer(resp)
        writer.writerow(["user", "bot", "visits", "duration_ms"])
        for row in aggregates:
            writer.writerow(
                [
                    row.get("user__username") or "",
                    row.get("bot_name") or "",
                    row.get("visits") or 0,
                    row.get("total_ms") or 0,
                ]
            )
        return resp

    def duration_display(self, obj: PageVisit) -> str:
        if obj.duration_ms is not None:
            return f"{(obj.duration_ms or 0) / 1000:.2f}s"
        if obj.duration_seconds is not None:
            return f"{obj.duration_seconds:.2f}s"
        return ""

    duration_display.short_description = "Duration"

    def conversation_link(self, obj: PageVisit) -> str:
        if not obj.conversation_session_id:
            return ""
        url = reverse("admin:telemetry_conversationsession_change", args=[obj.conversation_session_id])
        return format_html('<a href="{}">{}</a>', url, obj.conversation_session_id)

    conversation_link.short_description = "Conversation"

    def user_agent_preview(self, obj: PageVisit) -> str:
        ua = (obj.user_agent or "").strip()
        return (ua[:80] + "…") if len(ua) > 80 else ua

    user_agent_preview.short_description = "User-Agent"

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
                "log/<int:pk>/",
                self.admin_site.admin_view(self.log_view),
                name="telemetry_batchtestrun_log",
            ),
            path(
                "tail/<int:pk>/",
                self.admin_site.admin_view(self.log_view),
                name="telemetry_batchtestrun_tail",
            ),
            path(
                "session-log/<int:pk>/",
                self.admin_site.admin_view(self.session_log_view),
                name="telemetry_batchtestrun_session",
            ),
            path(
                "progress/<int:pk>/",
                self.admin_site.admin_view(self.progress_view),
                name="telemetry_batchtestrun_progress",
            ),
            path(
                "cancel/<int:pk>/",
                self.admin_site.admin_view(self.cancel_view),
                name="telemetry_batchtestrun_cancel",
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

        recent_runs = list(BatchTestRun.objects.all()[:20])
        cancel_flags = {run.id: is_cancel_requested(run.id) for run in recent_runs}
        for run in recent_runs:
            run.cancel_requested = cancel_flags.get(run.id, False)
        context = {
            "form": form,
            "recent_runs": recent_runs,
            "title": "Batch Tests",
        }
        return super().changelist_view(request, extra_context=context)

    def cancel_view(self, request, pk, *args, **kwargs):
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])

        run = get_object_or_404(BatchTestRun, pk=pk)
        redirect_url = reverse("admin:telemetry_batchtestrun_changelist")

        if run.status not in {BatchTestRun.STATUS_RUNNING, BatchTestRun.STATUS_PENDING}:
            messages.warning(request, "Batch run is not active; nothing to cancel.")
            return HttpResponseRedirect(redirect_url)

        triggered = request_cancel(run.id)
        if triggered:
            messages.info(request, f"Abbruch für Batch #{run.id} ausgelöst – der Lauf beendet sich in Kürze.")
        else:
            messages.info(request, f"Batch #{run.id} wartet bereits auf Abbruch.")
        return HttpResponseRedirect(redirect_url)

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

    def log_view(self, request, pk):
        run = get_object_or_404(BatchTestRun, pk=pk)
        if not run.result_file:
            raise Http404("No result file available")
        path = Path(run.result_file)
        if not path.exists():
            raise Http404("Result file not found")

        parsed = self._parse_result_log(path)
        entries = parsed["entries"]
        persona_names = sorted({entry["persona"] for entry in entries if entry["persona"]})

        context = {
            **self.admin_site.each_context(request),
            "title": f"Batch Log #{run.id}",
            "run": run,
            "path": path,
            "entries": entries,
            "header_lines": parsed["headers"],
            "entry_count": len(entries),
            "persona_names": persona_names,
        }
        return render(request, "admin/telemetry/batch_log.html", context)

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

    def _parse_result_log(self, path: Path) -> dict[str, list]:
        entries: list[dict] = []
        headers: list[str] = []
        pattern = re.compile(r"^\[(?P<timestamp>[^\]]+)\]\s+persona=(?P<persona>[^#]+?)(?:\s+#(?P<index>\d+))?$")

        current: dict | None = None
        section: str | None = None

        def ensure_block() -> dict:
            nonlocal current
            if current is None:
                current = {
                    "timestamp": "",
                    "persona": "",
                    "index": None,
                    "question": [],
                    "answer": [],
                    "notes": [],
                }
            return current

        def finalize(block: dict) -> None:
            question = "\n".join(block.get("question", [])).strip()
            answer = "\n".join(block.get("answer", [])).strip()
            notes = "\n".join(block.get("notes", [])).strip()
            entries.append(
                {
                    "timestamp": block.get("timestamp", ""),
                    "persona": block.get("persona", ""),
                    "index": block.get("index"),
                    "question": question,
                    "answer": answer,
                    "notes": notes,
                }
            )

        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                for raw_line in handle:
                    line = raw_line.rstrip("\n")
                    stripped = line.strip()

                    if not stripped:
                        if current and section in ("question", "answer"):
                            current[section].append("")
                        continue

                    if line.startswith("#"):
                        headers.append(line.lstrip("# ").strip())
                        continue

                    match = pattern.match(line)
                    if match:
                        if current:
                            finalize(current)
                        current = {
                            "timestamp": match.group("timestamp").strip(),
                            "persona": (match.group("persona") or "").strip(),
                            "index": int(match.group("index")) if match.group("index") else None,
                            "question": [],
                            "answer": [],
                            "notes": [],
                        }
                        section = None
                        continue

                    if stripped == "---":
                        if current:
                            finalize(current)
                        current = None
                        section = None
                        continue

                    if stripped.startswith("Q:"):
                        block = ensure_block()
                        section = "question"
                        text = stripped[2:]
                        if text.startswith(":"):
                            text = text[1:]
                        block[section].append(text.lstrip())
                        continue

                    if stripped.startswith("A:"):
                        block = ensure_block()
                        section = "answer"
                        text = stripped[2:]
                        if text.startswith(":"):
                            text = text[1:]
                        block[section].append(text.lstrip())
                        continue

                    if current and section in ("question", "answer"):
                        current[section].append(line)
                    elif current:
                        current["notes"].append(line)
                    else:
                        headers.append(stripped)
        except OSError:
            return {"headers": [], "entries": []}

        if current:
            finalize(current)

        return {"headers": headers, "entries": entries}

    def progress_view(self, request, pk):
        """Lightweight JSON endpoint to report batch run progress and ETA.

        Progress is derived from the result file by counting completed turn
        separators ("---"), which correspond to one Q/A cycle per persona.
        """
        run = get_object_or_404(BatchTestRun, pk=pk)

        total = int(run.question_count or 0)
        completed = 0
        if run.result_file and os.path.exists(run.result_file):
            try:
                with open(run.result_file, "r", encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        if line.strip() == "---":
                            completed += 1
            except OSError:
                completed = 0

        # Clamp completed to [0, total]
        if total > 0:
            completed = max(0, min(completed, total))

        # Compute elapsed and ETA
        now = timezone.now()
        if run.started_at:
            elapsed_s = (now - run.started_at).total_seconds() if run.status == BatchTestRun.STATUS_RUNNING else (run.finished_at - run.started_at).total_seconds() if run.finished_at else 0.0
        else:
            elapsed_s = 0.0

        if completed > 0 and total > 0 and run.status == BatchTestRun.STATUS_RUNNING:
            avg_per_item = max(0.1, elapsed_s / completed)
            remaining = max(0, total - completed)
            eta_s = avg_per_item * remaining
        else:
            eta_s = None

        percent = int((completed / total) * 100) if total > 0 else 0

        data = {
            "id": run.id,
            "status": run.status,
            "total": total,
            "completed": completed,
            "percent": percent,
            "elapsed_seconds": round(elapsed_s, 1),
            "eta_seconds": round(eta_s, 1) if eta_s is not None else None,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "text_only": bool(run.text_only),
            "personas": run.display_personas,
        }
        return JsonResponse(data)
