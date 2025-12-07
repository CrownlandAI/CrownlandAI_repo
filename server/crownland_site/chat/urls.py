from django.urls import path, include
from . import views


urlpatterns = [
    path("", views.home, name="home"),
    path("app/thevoice/", views.home, name="thevoice_home"),
    path("contact/", views.contact, name="contact"),
    path("about/crownlandai/", views.crownland_overview, name="crownland_overview"),
    path("neurotrust/", views.neurotrust, name="neurotrust"),
    path("accounts/login/", views.CrownlandLoginView.as_view(), name="login"),
    path("accounts/", include("django.contrib.auth.urls")),  # login/logout/password reset
]
