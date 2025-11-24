"""Middleware that constrains Overview-only accounts to the overview experience."""
from __future__ import annotations

from typing import Iterable, List

from django.conf import settings
from django.shortcuts import render
from django.urls import reverse
from django.utils.deprecation import MiddlewareMixin

from .constants import OVERVIEW_ACCESS_GROUP
from .utils import user_in_group


class OverviewAccessRestrictionMiddleware(MiddlewareMixin):
    """
    Prevent users in the Overview Access group from navigating beyond the overview page.

    These users should only see the overview deck plus auth endpoints (login/logout) so we intercept
    any other request and show a friendly message that instructs them to request broader access.
    """

    def __init__(self, get_response=None):
        super().__init__(get_response)
        self._allowed_paths: List[str] | None = None
        self._allowed_prefixes: List[str] | None = None

    def process_request(self, request):  # type: ignore[override]
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return None

        if not user_in_group(user, OVERVIEW_ACCESS_GROUP):
            return None

        if self._is_allowed_path(request.path):
            return None

        return render(request, "chat/overview_access_limited.html", status=403)

    def _is_allowed_path(self, path: str) -> bool:
        if self._allowed_paths is None:
            self._allowed_paths = list(self._build_allowed_paths())
        if self._allowed_prefixes is None:
            self._allowed_prefixes = self._build_allowed_prefixes()

        if path in self._allowed_paths:
            return True

        static_url = getattr(settings, "STATIC_URL", "")
        media_url = getattr(settings, "MEDIA_URL", "")
        if static_url and path.startswith(static_url):
            return True
        if media_url and path.startswith(media_url):
            return True

        for prefix in self._allowed_prefixes:
            if path.startswith(prefix):
                return True

        return False

    def _build_allowed_paths(self) -> Iterable[str]:
        yield reverse("crownland_overview")
        yield reverse("login")
        yield reverse("logout")

    def _build_allowed_prefixes(self) -> List[str]:
        prefixes: List[str] = []
        prefixes.append("/accounts")
        return prefixes
