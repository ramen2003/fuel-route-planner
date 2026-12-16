# Fuel Route Planner API

A Django API that takes a start and finish location in the USA and returns:

- the driving route, as GeoJSON and as an interactive map,
- the most cost-effective places to buy fuel along it, for a vehicle with a **500-mile range** and **10 mpg**,
- the **total fuel cost** of the trip.

Fuel prices come from the provided `fuel-prices-for-be-assessment.csv`. Routing uses the free public **OSRM** API, and each new route takes **exactly one** call to it.

![Map of a New York to Los Angeles plan](docs/map-new-york-los-angeles.png)

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate     # Python 3.12+
pip install -r requirements.txt
python manage.py migrate
python manage.py load_fuel_stations                    # ~2 s, loads 6,626 US truck stops
python manage.py runserver
```

- API: <http://127.0.0.1:8000/api/route/?start=New%20York,%20NY&finish=Los%20Angeles,%20CA>
- Map: <http://127.0.0.1:8000/?start=New%20York,%20NY&finish=Los%20Angeles,%20CA>
- Tests: `python manage.py test` (37 tests, no network access needed)

No API keys are needed. A Postman collection is in [`postman/`](postman/Fuel-Route-Planner.postman_collection.json).

## API

### `GET /api/route/?start=…&finish=…` (or `POST` with a JSON body)

| Parameter | Required | Description |
|---|---|---|
| `start`, `finish` | yes | `"City, ST"`, `"City, State"`, a ZIP code (`"10001"`) or `"lat,lon"`. Must be in the USA. |
| `stop_penalty` | no | Dollars a stop must save to be worth making. Default `5`. Use `0` for the strictly cheapest plan. |

Example response (New York, NY → Los Angeles, CA; trimmed):

```json
{
  "start":  {"query": "New York, NY", "resolved": "New York, NY", "lat": 40.662712, "lon": -73.938677, "source": "census"},
  "finish": {"query": "Los Angeles, CA", "resolved": "Los Angeles, CA", "lat": 34.019394, "lon": -118.410825, "source": "census"},
  "route": {
    "distance_miles": 2810.5,
    "duration_hours": 50.27,
    "geometry": {"type": "LineString", "coordinates": [[-73.93868, 40.66271], "…2,600 points…"]}
  },
  "fuel_stops": [
    {"stop": 1, "truckstop_id": 62790, "name": "7-ELEVEN #40084", "address": "US-46/US-1/US-9",
     "city": "Palisades Park", "state": "NJ", "lat": 40.847017, "lon": -73.997061,
     "mile_marker": 10.2, "miles_off_route": 8.2, "price_per_gallon": 3.099,
     "fuel_on_arrival_gallons": 0.0, "gallons_purchased": 39.6, "cost": 122.72},
    {"stop": 2, "name": "SHEETZ #639", "city": "Youngstown", "state": "OH", "mile_marker": 396.1,
     "price_per_gallon": 3.059, "gallons_purchased": 46.1, "cost": 141.02, "…": "…"}
  ],
  "summary": {
    "total_fuel_cost_usd": 860.04,
    "total_gallons_purchased": 281.0,
    "total_gallons_used": 281.05,
    "prefueled_gallons": 0.0,
    "average_price_paid": 3.061,
    "number_of_stops": 7,
    "stop_penalty_usd": 5.0,
    "strict_optimum_cost_usd": 852.51,
    "strict_optimum_stops": 17,
    "truck_stops_considered": 460
  },
  "assumptions": ["Vehicle range 500 miles at 10 mpg (50-gallon tank).", "…"],
  "map_url": "http://127.0.0.1:8000/api/route/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA",
  "meta": {"routing_api_calls": 1, "geocoding_api_calls": 0, "route_from_cache": false, "elapsed_ms": 1641.3}
}
```

`map_url` opens a Leaflet map of the same plan, with the route, numbered stops, prices, gallons and costs.

| Status | When |
|---|---|
| 400 | Missing or invalid parameters, or a location that cannot be found or is outside the USA |
| 422 | No drivable route, or a stretch longer than 500 miles with no truck stop |
| 502 | The routing service is unreachable |

Other endpoints: `GET /api/route/map/` (HTML map), `GET /api/health/`, and `/admin/` (browse the truck stops).

## How it works

```
start, finish ──► resolve offline (Census gazetteer) ──► 1 call to OSRM (full route geometry)
                                                                 │
             truck stops within 10 mi of the route ◄── KD-tree over the route
                                                                 │
                         fuel plan (exact DP) ──► JSON + map
```

1. **Locations are resolved offline.** The CSV has city and state but no coordinates. I built a compact gazetteer (`data/us_places.csv.gz`, 80k rows) from the public-domain US Census Gazetteer: places, county subdivisions and ZIP codes. It gives every truck stop a coordinate at import time and resolves the API's `start`/`finish` without any external call. Only free-form input the gazetteer can't match (for example a street address) falls back to Nominatim, and the response reports that call in `meta.geocoding_api_calls`.
2. **One routing call.** OSRM returns the full-resolution geometry, distance and duration in a single response. The decoded route is cached for 7 days, so repeat requests and the map page make **zero** routing calls.
3. **Corridor search in memory.** All truck stops are loaded once per process into numpy arrays. The route is densified to points every 0.25 mi and indexed in a KD-tree on unit-sphere vectors (correct great-circle distances). One vectorised query gives each nearby stop its distance from the route and its mile marker. There are no database queries per request.
4. **Fuel plan.** See below.

### Choosing where to fuel

This is the classic *gas station problem*: stops at known mile markers with known prices, a 50-gallon tank, and any amount can be bought at a stop.

- `cheapest_plan` is the textbook greedy algorithm. If a cheaper stop is within one tank, buy just enough to reach it; otherwise fill up and go to the cheapest stop in range. It finds the strictly cheapest plan.
- That plan often makes silly stops, like 1.2 gallons in Omaha because a stop 11 miles later is half a cent cheaper. So the API uses `plan_fuel_stops`, which exactly minimises **fuel cost + `stop_penalty` × stops** with dynamic programming over (stop, fuel level) in 0.1-gallon steps, vectorised with numpy. The penalty stands in for the driver's time and is **not** included in the reported cost.

For New York → Los Angeles, the default $5 penalty gives **7 stops for $860.04**, against 17 stops for $852.51 for the strict optimum (+0.9%). Seven is close to the minimum possible for a 2,810-mile trip with a 500-mile range. Both figures are in the response, and `stop_penalty=0` returns the strict optimum. A test checks that the two solvers agree when the penalty is 0.

### Assumptions

- The vehicle leaves with an empty tank and fills up at the cheapest truck stop within 15 miles of the start. If there is none, for example Houston (the nearest stop in the data is 40 miles out), it leaves with just enough fuel to reach the first stop on the route. That amount is reported as `prefueled_gallons` and is not included in the cost.
- Only the fuel needed is bought, so the tank is empty on arrival.
- Truck stops within 10 miles of the route are considered, and the short detour to reach one is ignored.
- Each truck stop is placed at its town's coordinates, since the CSV has addresses like "I-44, EXIT 283" but no coordinates.
- Canadian rows (620) are skipped. When a truck stop appears more than once (one row per fuel rack, 905 rows), its lowest price is used.

All of these values can be changed with environment variables (see `.env.example`).

## Performance

Measured locally (Apple Silicon, Python 3.13):

| Trip | First request (includes the OSRM call) | Repeat request |
|---|---|---|
| New York → Los Angeles (2,811 mi) | ~1.9 s, mostly OSRM | ~40 ms |
| Chicago → Denver (1,003 mi) | ~0.6 s | ~12 ms |

Planning itself (corridor search plus both solvers) takes 10–40 ms. Polyline decoding is vectorised, which was 140 ms with a Python loop.

## Project layout

```
config/                         Django settings and URLs
fuel_route/
  models.py                     FuelStation
  views.py, serializers.py      DRF API view and map page
  services/
    planner.py                  orchestrates one request
    locations.py                start/finish parsing and resolution
    gazetteer.py                offline US place lookup (Census)
    routing.py                  OSRM client (1 call, cached)
    stations.py                 in-memory index and route-corridor search
    optimizer.py                fuel plan: exact DP and greedy reference
    geo.py                      haversine, polyline decode, densify, simplify
    importer.py                 CSV → database
  management/commands/load_fuel_stations.py
  templates/fuel_route/map.html Leaflet map
  tests/                        optimizer, geometry, locations, importer, API
data/                           price CSV, gazetteer, 128 one-off geocodes
scripts/                        rebuild the gazetteer and the one-off geocodes
postman/                        Postman collection
```

## Data sources

- Fuel prices: `data/fuel-prices-for-be-assessment.csv` (provided).
- Place coordinates: US Census Bureau 2024 Gazetteer Files (public domain), rebuilt with `scripts/build_gazetteer.py`.
- 128 small towns missing from the Census files (such as Breezewood, PA) were geocoded once with OpenStreetMap Nominatim. The results are in `data/geocode_overrides.csv` (`scripts/geocode_missing.py`).
- Routing: OSRM public demo server (OpenStreetMap data). Map tiles: OpenStreetMap. For production, point `OSRM_BASE_URL` at a self-hosted OSRM.
