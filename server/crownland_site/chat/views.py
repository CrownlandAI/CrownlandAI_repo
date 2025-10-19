from django.shortcuts import render, redirect
from django.views.decorators.http import require_http_methods
from django.http import HttpRequest
from django.contrib.auth.decorators import login_required

POLARIS_ACCESS_GROUP = "Polaris Access"


@login_required(login_url="/accounts/login/")
def home(request: HttpRequest):
    user = request.user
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
    has_polaris_access = False
    try:
        has_polaris_access = user.groups.filter(name=POLARIS_ACCESS_GROUP).exists()
    except Exception:
        has_polaris_access = False
    context = {
        "greeting_name": display_name,
        "has_polaris_access": has_polaris_access,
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
