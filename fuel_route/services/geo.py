"""Small, dependency-light geometry helpers (miles, WGS84 lat/lon)."""

from __future__ import annotations

import numpy as np

EARTH_RADIUS_MILES = 3958.7613


def haversine_miles(lat1, lon1, lat2, lon2):
    """Great-circle distance in miles. Works on scalars or numpy arrays."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = (
        np.sin((lat2 - lat1) / 2.0) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def to_unit_vectors(lat, lon) -> np.ndarray:
    """Project lat/lon (degrees) onto the unit sphere, shape (N, 3).

    Euclidean (chord) distance between unit vectors is monotonic with the
    great-circle distance, which lets a plain KD-tree answer "nearest point
    on the route" queries correctly anywhere on Earth.
    """
    lat = np.radians(np.asarray(lat, dtype=float))
    lon = np.radians(np.asarray(lon, dtype=float))
    cos_lat = np.cos(lat)
    return np.column_stack((cos_lat * np.cos(lon), cos_lat * np.sin(lon), np.sin(lat)))


def chord_to_miles(chord):
    """Convert a unit-sphere chord length to a great-circle distance in miles."""
    return 2.0 * EARTH_RADIUS_MILES * np.arcsin(np.clip(np.asarray(chord) / 2.0, 0.0, 1.0))


def miles_to_chord(miles: float) -> float:
    return float(2.0 * np.sin(miles / (2.0 * EARTH_RADIUS_MILES)))


def decode_polyline(encoded: str, precision: int = 6) -> np.ndarray:
    """Decode a Google encoded polyline into an (N, 2) array of [lat, lon].

    Vectorised with numpy: a cross-country route (~160k characters) decodes in
    a couple of milliseconds instead of ~100 ms with a per-character loop.
    """
    if not encoded:
        return np.zeros((0, 2))
    chunks = np.frombuffer(encoded.encode("ascii"), dtype=np.uint8).astype(np.int64) - 63
    is_last = chunks < 0x20  # the final 5-bit chunk of each value has no continuation bit
    ends = np.flatnonzero(is_last)
    starts = np.concatenate(([0], ends[:-1] + 1))
    position = np.arange(len(chunks)) - np.repeat(starts, ends - starts + 1)
    values = np.add.reduceat((chunks & 0x1F) << (5 * position), starts)
    deltas = np.where(values & 1, ~(values >> 1), values >> 1)
    coords = np.cumsum(deltas[: len(deltas) // 2 * 2].reshape(-1, 2), axis=0)
    return coords / 10.0**precision


def cumulative_miles(points: np.ndarray) -> np.ndarray:
    """Cumulative distance (miles) along a [lat, lon] polyline, starting at 0."""
    if len(points) < 2:
        return np.zeros(len(points))
    seg = haversine_miles(points[:-1, 0], points[:-1, 1], points[1:, 0], points[1:, 1])
    return np.concatenate(([0.0], np.cumsum(seg)))


def densify(points: np.ndarray, cum: np.ndarray, step_miles: float) -> tuple[np.ndarray, np.ndarray]:
    """Resample a polyline so consecutive points are at most ``step_miles`` apart.

    Original vertices are kept, so curves are preserved; long straight
    segments get interpolated points. Returns (points, cumulative_miles).
    """
    if len(points) < 2 or cum[-1] == 0:
        return points, cum
    targets = np.arange(0.0, cum[-1], step_miles)
    all_cum = np.union1d(cum, targets)
    lat = np.interp(all_cum, cum, points[:, 0])
    lon = np.interp(all_cum, cum, points[:, 1])
    return np.column_stack((lat, lon)), all_cum


def simplify(points: np.ndarray, tolerance_deg: float) -> np.ndarray:
    """Ramer-Douglas-Peucker simplification (iterative) for compact map output."""
    n = len(points)
    if n < 3:
        return points
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue
        seg = points[start + 1 : end]
        a, b = points[start], points[end]
        ab = b - a
        norm = np.hypot(ab[0], ab[1])
        if norm == 0:
            dists = np.hypot(seg[:, 0] - a[0], seg[:, 1] - a[1])
        else:
            dists = np.abs(ab[0] * (seg[:, 1] - a[1]) - ab[1] * (seg[:, 0] - a[0])) / norm
        idx = int(np.argmax(dists))
        if dists[idx] > tolerance_deg:
            mid = start + 1 + idx
            keep[mid] = True
            stack.append((start, mid))
            stack.append((mid, end))
    return points[keep]
