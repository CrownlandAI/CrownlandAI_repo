from __future__ import annotations

import functools
import os


@functools.lru_cache(maxsize=1)
def setup_django():
    """
    Initialise Django once for tests that touch the ORM/Admin stack.
    Uses an in-memory SQLite DB to keep runs fast.
    """
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "server.crownland_site.crownland_site.settings")
    os.environ.setdefault("DJANGO_SQLITE_PATH", ":memory:")
    os.environ.setdefault("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver")
    import django  # type: ignore

    django.setup()
    from django.conf import settings  # type: ignore

    settings.ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]
    settings.TRACK_PAGE_VISITS = True

    from django.core.management import call_command  # type: ignore

    call_command("migrate", run_syncdb=True, verbosity=0)
    return True
