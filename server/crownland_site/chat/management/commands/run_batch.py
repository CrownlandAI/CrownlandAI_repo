from __future__ import annotations

import argparse

from django.core.management.base import BaseCommand, CommandError
from server.crownland_site.telemetry.batch_runner import (
    BatchRunError,
    execute_batch,
    normalise_personas,
    load_questions,
    DEFAULT_API_BASE,
)
from server.crownland_site.telemetry.models import BatchTestRun


class Command(BaseCommand):
    help = "Execute persona regression questions via websocket dialog"

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--personas",
            type=str,
            default="altman,anand,young,sun",
            help="Comma-separated persona slugs to exercise (default: all)",
        )
        parser.add_argument(
            "--source-file",
            type=str,
            default="test_questions.txt",
            help="Path to a questions file (one prompt per line)",
        )
        parser.add_argument(
            "--inline",
            type=str,
            default="",
            help="Inline questions (overrides --source-file)",
        )
        parser.add_argument(
            "--text-only",
            dest="text_only",
            action="store_true",
            default=True,
            help="Force text-only responses (default)",
        )
        parser.add_argument(
            "--allow-voice",
            dest="text_only",
            action="store_false",
            help="Allow voice responses (disables X-Text-Only override)",
        )
        parser.add_argument(
            "--api-base",
            type=str,
            default=DEFAULT_API_BASE,
            help="Base URL of the FastAPI service (default: %(default)s)",
        )

    def handle(self, *args, **options):
        persona_arg: str = options["personas"]
        personas = normalise_personas(p.strip() for p in persona_arg.split(","))
        try:
            questions, source_info, inline_blob = load_questions(
                options["source_file"], options["inline"]
            )
        except BatchRunError as exc:
            raise CommandError(str(exc)) from exc

        if not questions:
            raise CommandError("No questions found – supply --inline or a valid file")

        run = BatchTestRun.objects.create(
            personas=personas,
            text_only=bool(options["text_only"]),
            source_file=source_info if source_info else "",
            inline_questions=inline_blob or "",
        )

        try:
            summaries = execute_batch(
                personas=personas,
                questions=questions,
                text_only=bool(options["text_only"]),
                source_file=source_info,
                inline_blob=inline_blob or "",
                run=run,
                api_base=options["api_base"],
            )
        except BatchRunError as exc:
            raise CommandError(str(exc)) from exc
        except Exception as exc:
            raise CommandError(f"Batch execution failed: {exc}") from exc

        self.stdout.write(self.style.SUCCESS(
            f"Batch run complete ({len(personas)} personas, {len(questions)} questions)."
        ))

        last_session = summaries[-1].session_id if summaries else ""
        if run.result_file:
            self.stdout.write(f"Results: {run.result_file}")
        if run.session_log_path:
            self.stdout.write(f"Last session log: {run.session_log_path} ({last_session})")
