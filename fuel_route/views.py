from __future__ import annotations

from django.shortcuts import render
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import TripRequestSerializer
from .services.locations import LocationError
from .services.optimizer import NoFeasiblePlan
from .services.planner import plan_trip
from .services.routing import NoRouteFound, RoutingError
from .services.stations import get_station_index


def _run(request, data) -> tuple[dict, int]:
    """Validate input and plan the trip. Returns (body, http_status)."""
    serializer = TripRequestSerializer(data=data)
    if not serializer.is_valid():
        return {"error": "invalid_request", "details": serializer.errors}, status.HTTP_400_BAD_REQUEST
    if len(get_station_index()) == 0:
        return ({"error": "no_station_data",
                 "detail": "No fuel stations loaded. Run: python manage.py load_fuel_stations"},
                status.HTTP_503_SERVICE_UNAVAILABLE)
    try:
        data = serializer.validated_data
        plan = plan_trip(data["start"], data["finish"], stop_penalty=data.get("stop_penalty"))
        plan["map_url"] = request.build_absolute_uri(plan["map_url"])
        return plan, status.HTTP_200_OK
    except LocationError as exc:
        return {"error": "invalid_location", "detail": str(exc)}, status.HTTP_400_BAD_REQUEST
    except NoRouteFound as exc:
        return {"error": "no_route", "detail": str(exc)}, status.HTTP_422_UNPROCESSABLE_ENTITY
    except NoFeasiblePlan as exc:
        return {"error": "no_fuel_plan", "detail": str(exc)}, status.HTTP_422_UNPROCESSABLE_ENTITY
    except RoutingError as exc:
        return {"error": "routing_unavailable", "detail": str(exc)}, status.HTTP_502_BAD_GATEWAY


class FuelRouteView(APIView):
    """Plan the cheapest fuel stops between two US locations.

    GET  /api/route/?start=Chicago, IL&finish=Denver, CO
    POST /api/route/   {"start": "Chicago, IL", "finish": "Denver, CO"}
    """

    def get(self, request: Request) -> Response:
        body, code = _run(request, request.query_params)
        return Response(body, status=code)

    def post(self, request: Request) -> Response:
        body, code = _run(request, request.data)
        return Response(body, status=code)


def route_map(request):
    """Interactive Leaflet map of the same plan the API returns."""
    start = request.GET.get("start", "")
    finish = request.GET.get("finish", "")
    plan, code = (None, 200)
    if start and finish:
        plan, code = _run(request, request.GET)
    return render(request, "fuel_route/map.html",
                  {"plan": plan if code == 200 else None, "error": plan if code != 200 else None,
                   "start": start, "finish": finish}, status=code)


def health(request):
    from django.http import JsonResponse

    return JsonResponse({"status": "ok", "stations_loaded": len(get_station_index())})
