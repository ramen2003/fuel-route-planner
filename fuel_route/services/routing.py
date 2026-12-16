"""Driving route from the free public OSRM API: exactly one HTTP call per route."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings
from django.core.cache import cache

from .geo import decode_polyline, simplify

METERS_PER_MILE = 1609.344


class RoutingError(Exception):
    """The routing service failed or is unreachable."""


class NoRouteFound(Exception):
    """The routing service has no drivable route between the two points."""


@dataclass(frozen=True)
class Route:
    points: np.ndarray  # (N, 2) [lat, lon], full resolution
    distance_miles: float
    duration_seconds: float
    display_points: np.ndarray  # simplified copy for maps / JSON output


class OSRMClient:
    """Thin client for OSRM's ``/route/v1/driving`` endpoint.

    The full-resolution geometry comes back in that single response, so the
    API never needs a second call to the routing service. Responses are cached,
    which makes repeat requests (and the map page) free.
    """

    def __init__(self, base_url: str | None = None, timeout: float | None = None, session=None):
        conf = settings.FUEL_ROUTE
        self.base_url = (base_url or conf["OSRM_BASE_URL"]).rstrip("/")
        self.timeout = timeout or conf["HTTP_TIMEOUT_SECONDS"]
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", conf["USER_AGENT"])
        self.calls = 0  # external calls made by this client (for transparency)

    def route(self, start: tuple[float, float], finish: tuple[float, float]) -> tuple[Route, bool]:
        """Return (route, served_from_cache). ``start``/``finish`` are (lat, lon)."""
        key = self._cache_key(start, finish)
        cached = cache.get(key)
        if cached is not None:
            return cached, True

        coords = f"{start[1]:.6f},{start[0]:.6f};{finish[1]:.6f},{finish[0]:.6f}"
        url = f"{self.base_url}/route/v1/driving/{coords}"
        params = {"overview": "full", "geometries": "polyline6", "steps": "false", "alternatives": "false"}
        self.calls += 1
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            raise RoutingError(f"Routing service unreachable: {exc}") from exc

        try:
            payload = resp.json()
        except ValueError as exc:
            raise RoutingError(f"Routing service returned HTTP {resp.status_code}") from exc

        code = payload.get("code")
        if code in {"NoRoute", "NoSegment"} or (code == "Ok" and not payload.get("routes")):
            raise NoRouteFound("No drivable route between these locations.")
        if code != "Ok":
            raise RoutingError(f"Routing service error: {code} {payload.get('message', '')}".strip())

        best = payload["routes"][0]
        points = decode_polyline(best["geometry"], precision=6)
        route = Route(
            points=points,
            distance_miles=best["distance"] / METERS_PER_MILE,
            duration_seconds=best["duration"],
            display_points=simplify(points, settings.FUEL_ROUTE["MAP_SIMPLIFY_TOLERANCE_DEG"]),
        )
        # Cache the decoded, ready-to-use route so repeat requests skip all parsing.
        cache.set(key, route, settings.FUEL_ROUTE["ROUTE_CACHE_SECONDS"])
        return route, False

    def _cache_key(self, start, finish) -> str:
        raw = f"{self.base_url}|{start[0]:.5f},{start[1]:.5f}|{finish[0]:.5f},{finish[1]:.5f}"
        return "route:v2:" + hashlib.sha1(raw.encode()).hexdigest()
