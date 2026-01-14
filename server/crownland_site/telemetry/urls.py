from django.urls import path

from . import views

urlpatterns = [
    path("visit/heartbeat/", views.visit_heartbeat, name="telemetry_visit_heartbeat"),
]
