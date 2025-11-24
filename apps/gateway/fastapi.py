"""
FastAPI entry point for the Crownland AI gateway.

The module exposes a reusable `create_app` factory so tests and deployment
targets can import the app without triggering side effects.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates


PROJECT_ROOT = Path(__file__).resolve().parents[2]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

load_dotenv(PROJECT_ROOT / ".env")


def _configure_logging() -> None:
    """Ensure logging handlers are configured once."""
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    persona_logger = logging.getLogger("crownland.persona")
    persona_logger.setLevel(logging.DEBUG)
    if not persona_logger.hasHandlers():
        handler = logging.StreamHandler()
        handler.setLevel(logging.DEBUG)
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        handler.setFormatter(formatter)
        persona_logger.addHandler(handler)


def create_app() -> FastAPI:
    """Factory that constructs the FastAPI gateway application."""
    _configure_logging()

    app = FastAPI(title="Crownland Service")
    templates = Jinja2Templates(directory=str(PROJECT_ROOT / "frontend/login/templates"))

    from backend.api import bots as bots_router  # noqa: WPS433 – runtime import
    from backend.api.router_loader import include_bot_routers, load_bot_routes  # noqa: WPS433 – runtime import

    routes = load_bot_routes()
    if routes:
        include_bot_routers(app, routes)
    else:  # fallback for misconfigured system_map
        logging.getLogger("crownland.router_loader").warning(
            "No bot routes discovered; falling back to legacy static mounts."
        )
        from backend.api import polaris as polaris_router  # noqa: WPS433 – runtime import
        from backend.api import thevoice as thevoice_router  # noqa: WPS433 – runtime import

        app.include_router(thevoice_router.router, prefix="/api/thevoice")
        app.include_router(polaris_router.router, prefix="/api/polaris")
    app.include_router(bots_router.router, prefix="/api")

    @app.get("/login", response_class=HTMLResponse)
    async def login(request: Request):  # type: ignore[override]
        return templates.TemplateResponse("login.html", {"request": request})

    @app.post("/login", response_class=HTMLResponse)
    async def login_post(  # type: ignore[override]
        request: Request,
        username: str = Form(...),
        password: str = Form(...),
    ):
        if username == "alpha-user" and password == "77546643Cr!":
            return HTMLResponse(content=f"<h1>Welcome, {username}!</h1>", status_code=200)
        return templates.TemplateResponse("login.html", {"request": request, "error": "Invalid credentials"})

    _legacy_app_root = PROJECT_ROOT / "archive" / "legacy" / "frontend" / "thevoice"
    _legacy_enabled = os.getenv("ENABLE_LEGACY_UI", "").strip().lower() in {"1", "true", "yes"}
    if _legacy_enabled:
        if _legacy_app_root.is_dir():
            app.mount(
                "/app/thevoice",
                StaticFiles(directory=str(_legacy_app_root), html=True),
                name="thevoice_legacy_app",
            )
        else:
            logging.getLogger("crownland.legacy").warning(
                "ENABLE_LEGACY_UI set but no archived frontend found at %s", _legacy_app_root
            )

    return app


app = create_app()


def main() -> None:
    """Development helper to launch Uvicorn with the gateway app."""
    import uvicorn

    dev_host = os.environ.get("DEV_HOST", "127.0.0.1")
    dev_port = int(os.environ.get("DEV_PORT", "18002"))
    uvicorn.run(app, host=dev_host, port=dev_port, log_level="info")


if __name__ == "__main__":
    main()
