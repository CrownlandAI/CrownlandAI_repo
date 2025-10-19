import os
import sys
import logging
from fastapi import FastAPI, Request, Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
from dotenv import load_dotenv
from fastapi.templating import Jinja2Templates

logging.basicConfig(level=logging.DEBUG, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(PROJECT_ROOT)
load_dotenv(os.path.join(PROJECT_ROOT, ".env"))

app = FastAPI(title="Crownland Service")
templates = Jinja2Templates(directory=os.path.join(PROJECT_ROOT, "frontend/login/templates"))

persona_logger = logging.getLogger("crownland.persona")
persona_logger.setLevel(logging.DEBUG)
if not persona_logger.hasHandlers():
    handler = logging.StreamHandler()
    handler.setLevel(logging.DEBUG)
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    handler.setFormatter(formatter)
    persona_logger.addHandler(handler)

# ✅ Aggregator-Router einbinden
from backend.api import thevoice as thevoice_router
from backend.api import polaris as polaris_router

app.include_router(thevoice_router.router, prefix="/api/thevoice")
app.include_router(polaris_router.router, prefix="/api/polaris")

@app.get("/login", response_class=HTMLResponse)
async def login(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.post("/login", response_class=HTMLResponse)
async def login_post(request: Request, username: str = Form(...), password: str = Form(...)):
    if username == "alpha-user" and password == "77546643Cr!":
        return HTMLResponse(content=f"<h1>Welcome, {username}!</h1>", status_code=200)
    return templates.TemplateResponse("login.html", {"request": request, "error": "Invalid credentials"})

legacy_thevoice_app = os.path.join(PROJECT_ROOT, "legacy", "frontend", "thevoice")
if os.path.isdir(legacy_thevoice_app):
    app.mount(
        "/app/thevoice",
        StaticFiles(directory=legacy_thevoice_app, html=True),
        name="thevoice_legacy_app",
    )

if __name__ == "__main__":
    import uvicorn
    dev_port = int(os.environ.get("DEV_PORT", "18002"))
    uvicorn.run(app, host="127.0.0.1", port=dev_port, log_level="info")
