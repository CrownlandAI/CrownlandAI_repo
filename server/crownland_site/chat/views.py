import json

from django.shortcuts import render
from django.views.decorators.http import require_http_methods
from django.http import HttpRequest
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.urls import reverse

from .constants import POLARIS_ACCESS_GROUP, OVERVIEW_ACCESS_GROUP, NEUROTRUST_ACCESS_GROUP
from .utils import user_in_group
from backend.api.bots import load_bots_meta


class CrownlandLoginView(LoginView):
    """Custom login view that redirects Overview-only accounts to their landing page."""

    def get_success_url(self):
        if user_in_group(getattr(self.request, "user", None), OVERVIEW_ACCESS_GROUP):
            return reverse("crownland_overview")
        return super().get_success_url()


@login_required(login_url="/accounts/login/")
def home(request: HttpRequest):
    user = request.user
    if user_in_group(user, OVERVIEW_ACCESS_GROUP):
        return render(request, "chat/overview_access_limited.html", status=403)
    full_name = ""
    try:
        full_name = user.get_full_name().strip()  # type: ignore[attr-defined]
    except Exception:
        full_name = ""
    username = ""
    try:
        username = user.get_username()  # type: ignore[attr-defined]
    except Exception:
        username = getattr(user, "username", "")
    display_name = full_name or str(username or "").strip()
    has_polaris_access = user_in_group(user, POLARIS_ACCESS_GROUP)
    has_neurotrust_access = user_in_group(user, NEUROTRUST_ACCESS_GROUP)
    bot_catalog = []
    try:
        for bot in load_bots_meta(filter_ready=True):
            slug = bot.get("slug")
            if slug == "polaris" and not has_polaris_access:
                continue
            if slug == "neurotrust" and not has_neurotrust_access:
                continue
            bot_catalog.append(bot)
    except Exception:
        bot_catalog = []
    context = {
        "greeting_name": display_name,
        "has_polaris_access": has_polaris_access,
        "has_neurotrust_access": has_neurotrust_access,
        "bot_catalog_json": json.dumps(bot_catalog),
    }
    return render(request, "chat/home.html", context)


@require_http_methods(["POST"])
def contact(request: HttpRequest):
    # Minimal stub to accept contact form submissions.
    # In a later step, wire to email or persistence.
    name = request.POST.get("name", "").strip()
    email = request.POST.get("email", "").strip()
    message = request.POST.get("message", "").strip()

    # Very light validation
    ok = bool(name and email and message)
    ctx = {
        "submitted": True,
        "ok": ok,
        "name": name,
    }
    return render(request, "chat/home.html", ctx)


@login_required(login_url="/accounts/login/")
def crownland_overview(request: HttpRequest):
    """Architecture overview deck."""
    return render(request, "chat/crownland_overview.html")


@login_required(login_url="/accounts/login/")
def neurotrust(request: HttpRequest):
    """Dedicated NeuroTrust page with simplified voice UI."""
    user = request.user
    if not user_in_group(user, NEUROTRUST_ACCESS_GROUP):
        return render(request, "chat/overview_access_limited.html", status=403)

    return render(
        request,
        "chat/neurotrust.html",
        {
            "greeting_name": getattr(user, "get_full_name", lambda: "")() or getattr(user, "username", ""),
        },
    )
