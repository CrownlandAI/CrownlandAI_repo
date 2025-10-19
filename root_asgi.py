"""
ASGI aggregator that mounts Django at "/" and The Voice (FastAPI) under
"/api/thevoice" and "/app/thevoice" without touching the existing FastAPI core.

It preserves the original path expectations inside backend/main.py by
re-injecting the stripped mount prefix back into scope["path"].
"""
import os
from typing import Callable, Awaitable

from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

# Ensure Django settings are set before import
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "server.crownland_site.crownland_site.settings")

from server.crownland_site.crownland_site.asgi import django_asgi_app  # noqa: E402
from backend.main import app as fastapi_app  # noqa: E402


class PathPrefixer:
    """ASGI adapter that re-prefixes scope['path'] for mounted subapps.

    Starlette's Mount strips the mount path. Our FastAPI app expects
    its own prefixes (e.g., "/api/thevoice"). This wrapper restores
    that prefix so routes continue to match without modifying FastAPI.
    """

    def __init__(self, app: Callable, prefix: str):
        self.app = app
        self.prefix = prefix.rstrip("/")

    async def __call__(self, scope, receive, send):  # type: ignore[override]
        if scope["type"] in ("http", "websocket"):
            scope = dict(scope)
            path = scope.get("path", "")
            if not path.startswith("/"):
                path = "/" + path
            scope["path"] = f"{self.prefix}{path}"
            raw_path = scope.get("raw_path", b"")
            if raw_path:
                try:
                    raw_dec = raw_path.decode("utf-8", errors="ignore")
                except Exception:
                    raw_dec = path
                scope["raw_path"] = (f"{self.prefix}{raw_dec}").encode("utf-8")
        return await self.app(scope, receive, send)


_fallback_static = os.path.join(
    os.path.dirname(__file__), "server", "crownland_site", "chat", "static"
)
# Prefer a collected static root if configured and present; fall back to app static
_env_static = os.environ.get("DJANGO_STATIC_ROOT")
STATIC_DIR = _env_static if (_env_static and os.path.isdir(_env_static)) else _fallback_static

aggregated = Starlette(
    routes=[
        # FastAPI API surface (remains intact)
        Mount("/api/thevoice", app=PathPrefixer(fastapi_app, "/api/thevoice")),
        Mount("/api/polaris", app=PathPrefixer(fastapi_app, "/api/polaris")),
        # Static files for Django templates
        Mount("/static", app=StaticFiles(directory=STATIC_DIR), name="static"),
        # Everything else goes to Django (admin/auth/content)
        Mount("/", app=django_asgi_app),
    ]
)

# Uvicorn/Daphne entrypoint
app = aggregated
