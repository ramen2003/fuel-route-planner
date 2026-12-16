from decimal import Decimal
from unittest import mock

import numpy as np
from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings

from fuel_route.models import FuelStation
from fuel_route.services.stations import reset_station_index

from .test_geo import encode

# A straight 1,000-mile east-west route along latitude 35 (roughly OK/TX panhandle -> TN).
ROUTE_POINTS = np.column_stack((np.full(200, 35.0), np.linspace(-101.0, -83.4, 200)))
MILES = 1000.0

TEST_SETTINGS = {
    "CACHES": {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    "FUEL_ROUTE": {**settings.FUEL_ROUTE, "GEOCODER_FALLBACK": False},
}


def osrm_ok():
    resp = mock.Mock(status_code=200)
    resp.json.return_value = {
        "code": "Ok",
        "routes": [{"geometry": encode(ROUTE_POINTS), "distance": MILES * 1609.344, "duration": 15 * 3600}],
    }
    return resp


@override_settings(**TEST_SETTINGS)
class FuelRouteApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        lon_per_mile = (ROUTE_POINTS[-1, 1] - ROUTE_POINTS[0, 1]) / MILES
        prices = [3.40, 3.10, 2.90, 3.60, 3.00, 3.20, 2.95, 3.30]
        for i, (mile, price) in enumerate(zip([1, 150, 330, 480, 610, 760, 880, 990], prices)):
            FuelStation.objects.create(
                opis_id=i + 1, name=f"Stop {i + 1}", address="I-40", city=f"Town {i + 1}", state="TX",
                price=Decimal(str(price)), latitude=35.0, longitude=ROUTE_POINTS[0, 1] + mile * lon_per_mile,
                geocode_source="place",
            )
        # Far from the route: must be ignored.
        FuelStation.objects.create(opis_id=99, name="Far", address="", city="X", state="TX",
                                   price=Decimal("1.00"), latitude=38.0, longitude=-95.0, geocode_source="place")

    def setUp(self):
        cache.clear()
        reset_station_index()
        patcher = mock.patch("fuel_route.services.routing.requests.Session")
        self.session_cls = patcher.start()
        self.addCleanup(patcher.stop)
        self.session = self.session_cls.return_value
        self.session.headers = {}
        self.session.get.return_value = osrm_ok()

    def get(self, **params):
        params = {"start": "35.0,-101.0", "finish": "35.0,-83.4", **params}
        return self.client.get("/api/route/", params, HTTP_ACCEPT="application/json")

    def test_returns_route_stops_and_total_cost(self):
        resp = self.get()
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body["route"]["distance_miles"], 1000.0)
        self.assertEqual(body["route"]["geometry"]["type"], "LineString")
        self.assertNotIn("Far", [s["name"] for s in body["fuel_stops"]])
        total = sum(s["cost"] for s in body["fuel_stops"])
        self.assertAlmostEqual(body["summary"]["total_fuel_cost_usd"], total, delta=0.05)
        self.assertAlmostEqual(body["summary"]["total_gallons_purchased"], 100.0, delta=0.1)
        self.assertTrue(body["map_url"].startswith("http://testserver/api/route/map/?"))

    def test_exactly_one_routing_call_then_cache(self):
        first = self.get().json()
        second = self.get().json()
        self.assertEqual(self.session.get.call_count, 1)
        self.assertEqual(first["meta"]["routing_api_calls"], 1)
        self.assertEqual(second["meta"]["routing_api_calls"], 0)
        self.assertTrue(second["meta"]["route_from_cache"])

    def test_post_json_body(self):
        resp = self.client.post("/api/route/", {"start": "35.0,-101.0", "finish": "35.0,-83.4"},
                                content_type="application/json")
        self.assertEqual(resp.status_code, 200)

    def test_zero_penalty_is_the_strict_optimum(self):
        body = self.get(stop_penalty=0).json()
        self.assertAlmostEqual(body["summary"]["total_fuel_cost_usd"],
                               body["summary"]["strict_optimum_cost_usd"], delta=0.5)

    def test_validation_errors(self):
        self.assertEqual(self.client.get("/api/route/", {"start": "Chicago, IL"}).status_code, 400)
        resp = self.get(start="Atlantis, ZZ")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"], "invalid_location")
        self.assertEqual(self.get(stop_penalty=-1).status_code, 400)

    def test_no_route(self):
        self.session.get.return_value.json.return_value = {"code": "NoRoute", "routes": []}
        resp = self.get()
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()["error"], "no_route")

    def test_routing_service_down(self):
        import requests

        self.session.get.side_effect = requests.ConnectionError("boom")
        self.assertEqual(self.get().status_code, 502)

    def test_map_page_renders(self):
        resp = self.client.get("/api/route/map/", {"start": "35.0,-101.0", "finish": "35.0,-83.4"})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Total fuel cost")
        self.assertContains(resp, 'id="plan-data"')

    def test_health(self):
        self.assertEqual(self.client.get("/api/health/").json(), {"status": "ok", "stations_loaded": 9})
