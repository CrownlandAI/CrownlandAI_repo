import os
from pathlib import Path

from backend.core.paths import ROOT as CROWN_ROOT
from backend.core.paths import SYSTEM_MAP, VAR_ROOT


BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-insecure-secret-key")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") not in ("0", "false", "False")
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Public UI
    "server.crownland_site.chat",
    # Telemetry / admin logging of conversations
    "server.crownland_site.telemetry",
    # Bot blueprint wizard
    "server.crownland_site.botbuilder",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "server.crownland_site.telemetry.middleware.VisitTrackingMiddleware",
    "server.crownland_site.chat.middleware.OverviewAccessRestrictionMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "server.crownland_site.crownland_site.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

WSGI_APPLICATION = "server.crownland_site.crownland_site.wsgi.application"

# Simple SQLite default; you can switch to Postgres via env later
sqlite_path = Path(os.environ.get("DJANGO_SQLITE_PATH") or (VAR_ROOT / "db" / "crownland.sqlite3"))
sqlite_path.parent.mkdir(parents=True, exist_ok=True)

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": str(sqlite_path),
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
default_static_root = VAR_ROOT / "static_root"
default_static_root.mkdir(parents=True, exist_ok=True)
STATIC_ROOT = os.environ.get("DJANGO_STATIC_ROOT") or str(default_static_root)

# We serve static via Starlette in apps.gateway.asgi (via the root_asgi shim) for dev. Keeping this here for
# completeness; collectstatic can be wired later for deployment.
# Example to also expose the existing frontend assets via Django's static tag:
# STATICFILES_DIRS = [ BASE_DIR.parent.parent / "frontend" ]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Auth redirects
LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/accounts/login/"

# Bot builder defaults
BOTBUILDER_ROOT = Path(os.environ.get("BOTBUILDER_ROOT") or CROWN_ROOT)
BOTBUILDER_SYSTEM_MAP = Path(os.environ.get("BOTBUILDER_SYSTEM_MAP") or SYSTEM_MAP)

# Visit tracking / retention
_track_visits_raw = os.environ.get("TRACK_PAGE_VISITS", "1")
TRACK_PAGE_VISITS = str(_track_visits_raw).strip().lower() not in {"0", "false", "no"}
VISIT_RETENTION_DAYS = int(os.environ.get("VISIT_RETENTION_DAYS", "30") or 30)
