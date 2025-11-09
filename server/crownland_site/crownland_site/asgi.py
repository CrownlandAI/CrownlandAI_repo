import os

from django.core.asgi import get_asgi_application


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "server.crownland_site.crownland_site.settings")
django_asgi_app = get_asgi_application()

# This module exposes `django_asgi_app` to be mounted by apps.gateway.asgi (or the root_asgi shim)
