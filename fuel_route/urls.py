from django.urls import path

from . import views

app_name = "fuel_route"

urlpatterns = [
    path("", views.route_map, name="route-map"),
    path("api/route/", views.FuelRouteView.as_view(), name="route"),
    path("api/route/map/", views.route_map, name="route-map-api"),
    path("api/health/", views.health, name="health"),
]
