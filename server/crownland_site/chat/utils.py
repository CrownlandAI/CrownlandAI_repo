"""Utility helpers for the Crownland site app."""
from __future__ import annotations

from django.contrib.auth.models import AbstractBaseUser


def user_in_group(user: AbstractBaseUser, group_name: str) -> bool:
    """Return True if the user is associated with the given Django group."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    try:
        return user.groups.filter(name=group_name).exists()
    except Exception:
        return False
