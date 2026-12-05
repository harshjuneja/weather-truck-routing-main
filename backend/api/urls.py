from django.urls import path

from . import views

urlpatterns = [
    path("health", views.health),
    path("plan", views.plan),
    path("heatmap", views.heatmap),
    path("routes", views.routes),
    path("assess", views.assess),
    path("heatmap-assess", views.heatmap_assess),
]
