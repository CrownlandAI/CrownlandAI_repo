from django.contrib import admin
from django.urls import path, include


urlpatterns = [
    path("admin/", admin.site.urls),
    path("telemetry/", include("server.crownland_site.telemetry.urls")),
    path("", include("server.crownland_site.chat.urls")),
]
