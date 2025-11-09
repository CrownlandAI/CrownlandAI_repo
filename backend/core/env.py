"""Helpers for loading environment variables with secret-store fallbacks."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional


def _read_secret_file(path: str) -> Optional[str]:
    file_path = Path(path).expanduser()
    try:
        data = file_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError:
        return None
    return data.strip() or None


def get_env(name: str, *, default: Optional[str] = None, allow_blank: bool = False) -> Optional[str]:
    """Return the environment variable, allowing `_FILE` fallbacks for secret stores.

    The lookup order is:
      1. Direct environment value (`NAME`). Blank strings are treated as missing unless
         `allow_blank=True`.
      2. Secret file pointer (`NAME_FILE`); if the file exists its content (stripped) wins.
      3. Provided default value.
    """

    raw = os.getenv(name)
    if raw is not None:
        if raw or allow_blank:
            return raw

    file_hint = os.getenv(f"{name}_FILE")
    if file_hint:
        file_value = _read_secret_file(file_hint)
        if file_value is not None:
            return file_value

    return default
