"""
Gateway application package providing ASGI and FastAPI entry points.
"""

from .fastapi import create_app as create_fastapi_app, app as fastapi_app  # noqa: F401
from .asgi import create_app as create_gateway_app, app as asgi_app  # noqa: F401

__all__ = [
    "create_fastapi_app",
    "fastapi_app",
    "create_gateway_app",
    "asgi_app",
]

