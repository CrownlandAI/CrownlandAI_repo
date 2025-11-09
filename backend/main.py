"""
Backward-compatible shim for the FastAPI gateway.

New code should import from `apps.gateway.fastapi`. This module re-exports the
same objects so existing deployment targets keep working until updated.
"""

from apps.gateway.fastapi import app, create_app, main  # noqa: F401

__all__ = ["app", "create_app", "main"]


if __name__ == "__main__":
    main()
