"""
Backward-compatible shim for the ASGI gateway.

The full implementation now lives in `apps.gateway.asgi`. Importing this module
keeps external deployment targets (`root_asgi:app`) functional until they are
migrated.
"""

from apps.gateway.asgi import app, create_app, PathPrefixer  # noqa: F401

__all__ = ["app", "create_app", "PathPrefixer"]
