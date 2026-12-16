import numpy as np
from django.test import SimpleTestCase

from fuel_route.services.geo import cumulative_miles, decode_polyline, densify, haversine_miles, simplify
from fuel_route.services.stations import StationIndex, StationRecord


def encode(points, precision=6):
    """Reference encoder (Google's algorithm) used to test the vectorised decoder."""
    factor, out, prev = 10**precision, [], (0, 0)
    for lat, lon in points:
        cur = (round(lat * factor), round(lon * factor))
        for delta in (cur[0] - prev[0], cur[1] - prev[1]):
            v = ~(delta << 1) if delta < 0 else delta << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        prev = cur
    return "".join(out)


class GeoTests(SimpleTestCase):
    def test_haversine_new_york_to_los_angeles(self):
        self.assertAlmostEqual(float(haversine_miles(40.7128, -74.0060, 34.0522, -118.2437)), 2445, delta=5)

    def test_decode_google_reference_polyline(self):
        # Example from Google's polyline documentation (precision 5).
        pts = decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", precision=5)
        np.testing.assert_allclose(pts, [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]])

    def test_decode_round_trip_precision_6(self):
        rng = np.random.default_rng(1)
        pts = np.column_stack((rng.uniform(25, 49, 500), rng.uniform(-124, -67, 500)))
        np.testing.assert_allclose(decode_polyline(encode(pts)), pts, atol=1e-6)

    def test_densify_keeps_length_and_caps_spacing(self):
        pts = np.array([[35.0, -100.0], [35.0, -99.0]])
        cum = cumulative_miles(pts)
        dense, dense_cum = densify(pts, cum, 0.25)
        self.assertAlmostEqual(dense_cum[-1], cum[-1])
        self.assertLessEqual(np.diff(dense_cum).max(), 0.25 + 1e-9)

    def test_simplify_drops_collinear_points(self):
        pts = np.column_stack((np.linspace(30, 31, 100), np.linspace(-100, -99, 100)))
        self.assertEqual(len(simplify(pts, 1e-4)), 2)


class StationIndexTests(SimpleTestCase):
    def test_finds_stations_near_route_with_mile_markers(self):
        route = np.array([[35.0, -100.0], [35.0, -98.0]])  # ~113 miles due east
        records = [
            StationRecord(1, 1, "On route", "", "A", "TX", 3.0, 35.0, -99.0),
            StationRecord(2, 2, "Just off", "", "B", "TX", 3.0, 35.05, -98.5),
            StationRecord(3, 3, "Far away", "", "C", "TX", 3.0, 36.0, -99.0),
        ]
        hits = {h.station.name: h for h in StationIndex(records).along_route(route, corridor_miles=10)}
        self.assertEqual(set(hits), {"On route", "Just off"})
        self.assertAlmostEqual(hits["On route"].mile, 56.6, delta=0.5)
        self.assertAlmostEqual(hits["Just off"].off_route_miles, 3.45, delta=0.2)
