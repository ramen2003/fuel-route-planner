"""Orchestrates a trip: resolve locations -> one routing call -> stations -> plan."""

from __future__ import annotations

import time
from urllib.parse import urlencode

import numpy as np
from django.conf import settings
from django.urls import reverse

from .locations import LocationResolver
from .optimizer import Candidate, cheapest_plan, plan_fuel_stops
from .routing import OSRMClient
from .stations import get_station_index


def plan_trip(start_text: str, finish_text: str, *, stop_penalty: float | None = None,
              resolver=None, router=None) -> dict:
    """Build the full API payload for a trip. Raises the services' exceptions."""
    t0 = time.perf_counter()
    conf = settings.FUEL_ROUTE
    resolver = resolver or LocationResolver()
    router = router or OSRMClient()

    start = resolver.resolve(start_text)
    finish = resolver.resolve(finish_text)
    route, cached = router.route(start.latlon, finish.latlon)

    on_route = get_station_index().along_route(
        route.points, corridor_miles=conf["CORRIDOR_MILES"], total_miles=route.distance_miles
    )
    candidates = [Candidate(s.mile, s.station.price, s) for s in on_route]
    vehicle = dict(
        total_miles=route.distance_miles,
        max_range_miles=conf["MAX_RANGE_MILES"],
        mpg=conf["MPG"],
        start_window_miles=conf["START_WINDOW_MILES"],
    )
    if stop_penalty is None:
        stop_penalty = conf["STOP_PENALTY_USD"]
    plan = plan_fuel_stops(candidates, stop_penalty=stop_penalty, **vehicle)
    strict = cheapest_plan(candidates, **vehicle)

    stops = []
    for n, p in enumerate(plan.purchases, start=1):
        s = p.candidate.ref.station
        stops.append({
            "stop": n,
            "truckstop_id": s.opis_id,
            "name": s.name,
            "address": s.address,
            "city": s.city,
            "state": s.state,
            "lat": round(s.lat, 6),
            "lon": round(s.lon, 6),
            "mile_marker": round(p.candidate.mile, 1),
            "miles_off_route": round(p.candidate.ref.off_route_miles, 1),
            "price_per_gallon": round(s.price, 3),
            "fuel_on_arrival_gallons": round(p.fuel_on_arrival, 2),
            "gallons_purchased": round(p.gallons, 2),
            "cost": round(p.cost, 2),
        })

    total_gallons_used = route.distance_miles / conf["MPG"]
    assumptions = [
        f"Vehicle range {conf['MAX_RANGE_MILES']:.0f} miles at {conf['MPG']:.0f} mpg "
        f"({conf['MAX_RANGE_MILES'] / conf['MPG']:.0f}-gallon tank).",
        f"Truck stops within {conf['CORRIDOR_MILES']:.0f} miles of the route are considered; "
        "each is placed at its town's coordinates.",
        "Only the fuel needed to finish is bought; the tank is empty on arrival.",
        f"A stop is only added if it saves at least ${stop_penalty:g} (a planning penalty for "
        "the driver's time, not included in the cost). summary.strict_optimum_cost_usd is the cheapest "
        "possible plan, whatever the number of stops.",
    ]
    if plan.prefueled_gallons:
        assumptions.insert(1, f"No truck stop within {conf['START_WINDOW_MILES']:.0f} miles of the start, so the "
                              f"vehicle leaves with just enough fuel to reach the first one "
                              f"({plan.prefueled_gallons:.1f} gal, not included in the cost).")
    else:
        assumptions.insert(1, "The vehicle leaves empty and fills up at the cheapest truck stop "
                              f"within {conf['START_WINDOW_MILES']:.0f} miles of the start.")

    geometry = np.round(route.display_points[:, ::-1], 5).tolist()  # GeoJSON is [lon, lat]
    params = {"start": start_text, "finish": finish_text}
    if stop_penalty != conf["STOP_PENALTY_USD"]:
        params["stop_penalty"] = f"{stop_penalty:g}"
    query = urlencode(params)

    return {
        "start": start.as_dict(),
        "finish": finish.as_dict(),
        "route": {
            "distance_miles": round(route.distance_miles, 1),
            "duration_hours": round(route.duration_seconds / 3600, 2),
            "geometry": {
                "type": "LineString",
                "coordinates": geometry,
            },
        },
        "fuel_stops": stops,
        "summary": {
            "total_fuel_cost_usd": round(plan.total_cost, 2),
            "total_gallons_purchased": round(plan.total_gallons, 2),
            "total_gallons_used": round(total_gallons_used, 2),
            "prefueled_gallons": round(plan.prefueled_gallons, 2),
            "average_price_paid": round(plan.total_cost / plan.total_gallons, 3) if plan.total_gallons else None,
            "number_of_stops": len(stops),
            "stop_penalty_usd": stop_penalty,
            "strict_optimum_cost_usd": round(strict.total_cost, 2),
            "strict_optimum_stops": len(strict.purchases),
            "truck_stops_considered": len(candidates),
        },
        "assumptions": assumptions,
        "map_url": f"{reverse('fuel_route:route-map-api')}?{query}",
        "meta": {
            "routing_api_calls": router.calls,
            "geocoding_api_calls": resolver.calls,
            "route_from_cache": cached,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        },
    }
