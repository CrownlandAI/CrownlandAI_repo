from django.urls import path
from . import views


urlpatterns = [
    path("", views.home, name="home"),
    path("app/thevoice/", views.home, name="thevoice_home"),
    path("contact/", views.contact, name="contact"),
]

