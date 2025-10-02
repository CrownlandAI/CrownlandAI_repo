from django.shortcuts import render, redirect
from django.views.decorators.http import require_http_methods
from django.http import HttpRequest
from django.contrib.auth.decorators import login_required


@login_required(login_url="/accounts/login/")
def home(request: HttpRequest):
    return render(request, "chat/home.html")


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
