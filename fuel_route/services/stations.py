"""In-memory spatial index of truck stops, and route-corridor search.

All ~6.6k US truck stops are loaded from the database once per process into
numpy arrays (a few hundred KB). Finding the stations along a route is then
pure vectorised math with no database query per request.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from .geo import chord_to_miles, cumulative_miles, densify, miles_to_chord, to_unit_vectors


@dataclass(frozen=True)
class StationRecord:
    id: int
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    price: float
    lat: float
    lon: float


@dataclass(frozen=True)
class StationOnRoute:
    station: StationRecord
    mile: float  # position along the route
    off_route_miles: float  # straight-line distance from the route


class StationIndex:
    def __init__(self, records: list[StationRecord]):
        self.records = records
        self.lat = np.array([r.lat for r in records], dtype=float)
        self.lon = np.array([r.lon for r in records], dtype=float)
        self.xyz = to_unit_vectors(self.lat, self.lon) if records else np.zeros((0, 3))

    def __len__(self) -> int:
        return len(self.records)

    def along_route(
        self,
        points: np.ndarray,
        corridor_miles: float,
        total_miles: float | None = None,
        step_miles: float = 0.25,
    ) -> list[StationOnRoute]:
        """Stations within ``corridor_miles`` of the route, with their mile marker.

        The route is densified to ``step_miles`` so long straight segments do
        not hide nearby stations, then a KD-tree over the route answers
        "nearest route point" for every candidate station at once.
        """
        if not self.records or len(points) < 2:
            return []

        cum = cumulative_miles(points)
        dense, dense_cum = densify(points, cum, step_miles)
        if total_miles and dense_cum[-1] > 0:
            # Report mile markers on the routing service's own distance scale.
            dense_cum = dense_cum * (total_miles / dense_cum[-1])

        # Cheap bounding-box prefilter before the exact search.
        pad_lat = corridor_miles / 69.0 + 0.01
        pad_lon = corridor_miles / (69.0 * max(np.cos(np.radians(np.abs(dense[:, 0]).max())), 0.2)) + 0.01
        mask = (
            (self.lat >= dense[:, 0].min() - pad_lat)
            & (self.lat <= dense[:, 0].max() + pad_lat)
            & (self.lon >= dense[:, 1].min() - pad_lon)
            & (self.lon <= dense[:, 1].max() + pad_lon)
        )
        candidates = np.flatnonzero(mask)
        if candidates.size == 0:
            return []

        tree = cKDTree(to_unit_vectors(dense[:, 0], dense[:, 1]))
        chord, nearest = tree.query(self.xyz[candidates], distance_upper_bound=miles_to_chord(corridor_miles))
        hit = np.isfinite(chord)
        off_route = chord_to_miles(chord[hit])
        miles = dense_cum[nearest[hit]]

        return [
            StationOnRoute(self.records[idx], float(mile), float(off))
            for idx, mile, off in zip(candidates[hit], miles, off_route)
        ]


_index: StationIndex | None = None
_lock = threading.Lock()


def get_station_index() -> StationIndex:
    """Process-wide index, built lazily from the database on first use."""
    global _index
    if _index is None:
        with _lock:
            if _index is None:
                from ..models import FuelStation

                rows = FuelStation.objects.values_list(
                    "id", "opis_id", "name", "address", "city", "state", "price", "latitude", "longitude"
                )
                _index = StationIndex(
                    [StationRecord(r[0], r[1], r[2], r[3], r[4], r[5], float(r[6]), r[7], r[8]) for r in rows]
                )
    return _index


def reset_station_index() -> None:
    global _index
    with _lock:
        _index = None
