"""Choosing where to buy fuel along a fixed route.

The route is a line: truck stops sit at known mile markers with known prices,
the tank holds ``max_range / mpg`` gallons, and the driver may buy any amount
at any stop.

Two solvers live here:

``cheapest_plan`` – the textbook greedy algorithm for this "gas station
problem". It gives the strictly cheapest plan, but that plan often pulls in
for a 1-gallon top-up because the next stop is a cent cheaper.

``plan_fuel_stops`` – what the API uses. It minimises

    fuel cost + stop_penalty × number of stops

exactly, with dynamic programming over (stop, fuel level) in 0.1-gallon steps.
The penalty is a planning device that models a driver's time, so a stop has
to save at least that many dollars to be worth making. It is never added to
the reported cost. With ``stop_penalty=0`` it matches ``cheapest_plan``, which
the tests check.

Assumptions (also returned by the API):

* The vehicle leaves with an empty tank and fills up at the cheapest truck stop
  within ``start_window_miles`` of the start. If there is none, it leaves with
  just enough fuel to reach the first truck stop on the route; that fuel is
  reported as ``prefueled_gallons`` and not counted in the cost.
* It arrives with an (almost) empty tank: only the fuel needed is bought.
* Fuel used on the short detour from the highway to a truck stop is ignored.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

EPS = 1e-9
GALLON_STEP = 0.1  # fuel resolution of the DP


class NoFeasiblePlan(Exception):
    """A stretch of the route is longer than one tank with no truck stop."""

    def __init__(self, from_mile: float, to_mile: float, max_range: float):
        self.from_mile = from_mile
        self.to_mile = to_mile
        super().__init__(
            f"No truck stop between mile {from_mile:.0f} and mile {to_mile:.0f} "
            f"({to_mile - from_mile:.0f} miles); the vehicle's range is {max_range:.0f} miles."
        )


@dataclass(frozen=True)
class Candidate:
    """A truck stop projected onto the route."""

    mile: float  # distance from the start along the route
    price: float  # USD per gallon
    ref: Any = None  # whatever the caller wants back (station record)


@dataclass(frozen=True)
class Purchase:
    candidate: Candidate
    gallons: float
    cost: float
    fuel_on_arrival: float  # gallons in the tank when pulling in


@dataclass
class FuelPlan:
    purchases: list[Purchase] = field(default_factory=list)
    total_gallons: float = 0.0
    total_cost: float = 0.0
    prefueled_gallons: float = 0.0  # fuel assumed in the tank at the start (no stop nearby)

    def add(self, candidate: Candidate, gallons: float, fuel_on_arrival: float) -> None:
        cost = gallons * candidate.price
        self.purchases.append(Purchase(candidate, gallons, cost, fuel_on_arrival))
        self.total_gallons += gallons
        self.total_cost += cost


@dataclass(frozen=True)
class _Node:
    mile: float
    price: float  # inf = cannot buy here (start with no truck stop nearby), -1 = destination
    candidate: Candidate | None


def _build_nodes(candidates, total_miles, max_range_miles, start_window_miles):
    """Start node, stations in route order, destination; plus whether the start is a truck stop."""
    stations = sorted(
        (c for c in candidates if -EPS <= c.mile <= total_miles + EPS),
        key=lambda c: (c.mile, c.price),
    )
    near_start = [c for c in stations if c.mile <= start_window_miles]
    if near_start:
        first = min(near_start, key=lambda c: (c.price, c.mile))
        stations.remove(first)
        nodes = [_Node(0.0, first.price, first)]
        fuel_at_start = True
    else:
        nodes = [_Node(0.0, float("inf"), None)]
        fuel_at_start = False
    nodes += [_Node(max(c.mile, 0.0), c.price, c) for c in stations]
    nodes.append(_Node(total_miles, -1.0, None))

    for a, b in zip(nodes, nodes[1:]):
        if b.mile - a.mile > max_range_miles + EPS:
            raise NoFeasiblePlan(a.mile, b.mile, max_range_miles)
    return nodes, fuel_at_start


def plan_fuel_stops(
    candidates: list[Candidate],
    total_miles: float,
    max_range_miles: float = 500.0,
    mpg: float = 10.0,
    start_window_miles: float = 15.0,
    stop_penalty: float = 0.0,
) -> FuelPlan:
    """Minimise fuel cost + ``stop_penalty`` per stop (exact DP, 0.1 gal steps)."""
    if total_miles <= 0:
        return FuelPlan()
    nodes, fuel_at_start = _build_nodes(candidates, total_miles, max_range_miles, start_window_miles)

    levels = int(round(max_range_miles / mpg / GALLON_STEP))  # tank capacity in steps
    level_idx = np.arange(levels + 1)
    # Fuel consumed from the start to each node, in whole steps (rounding never accumulates).
    used = np.rint(np.array([n.mile for n in nodes]) / mpg / GALLON_STEP).astype(int)

    # dp[g] = cheapest cost to arrive at the current node with g steps in the tank.
    prefuel = 0 if fuel_at_start else int(used[1] - used[0])  # just enough for the first stop
    dp = np.full(levels + 1, np.inf)
    dp[prefuel] = 0.0
    arrive_from: list[np.ndarray] = []  # per node: tank level before buying, for each level after

    for k, node in enumerate(nodes[:-1]):
        after = dp.copy()
        before = level_idx.copy()
        if np.isfinite(node.price):
            step_price = node.price * GALLON_STEP
            shifted = dp - level_idx * step_price  # cost "per starting level", buying is linear
            run_min = np.minimum.accumulate(shifted)
            run_arg = np.maximum.accumulate(np.where(shifted <= run_min, level_idx, 0))
            buy = run_min + level_idx * step_price + stop_penalty
            better = buy < after - 1e-12
            after[better] = buy[better]
            before[better] = run_arg[better]
        arrive_from.append(before)

        burn = used[k + 1] - used[k]
        dp = np.full(levels + 1, np.inf)
        if burn <= levels:
            dp[: levels + 1 - burn] = after[burn:]

    if not np.isfinite(dp).any():  # defensive; the gap check above should prevent this
        raise NoFeasiblePlan(0.0, total_miles, max_range_miles)

    # Backtrack from the destination with the least fuel left over.
    level = int(np.argmin(dp))
    steps: list[tuple[int, int, int]] = []  # (node index, arrival level, level after buying)
    for k in range(len(nodes) - 2, -1, -1):
        level_after = level + (used[k + 1] - used[k])
        level_before = int(arrive_from[k][level_after])
        if level_after > level_before:
            steps.append((k, level_before, level_after))
        level = level_before

    plan = FuelPlan(prefueled_gallons=prefuel * GALLON_STEP)
    for k, before, after in reversed(steps):
        plan.add(nodes[k].candidate, (after - before) * GALLON_STEP, before * GALLON_STEP)
    return plan


def cheapest_plan(
    candidates: list[Candidate],
    total_miles: float,
    max_range_miles: float = 500.0,
    mpg: float = 10.0,
    start_window_miles: float = 15.0,
) -> FuelPlan:
    """Strictly cheapest plan (greedy, exact; optimal for linear prices).

    At a stop, look ahead one full tank. If a cheaper stop (or the
    destination) is reachable, buy just enough to reach the nearest one.
    Otherwise this is the cheapest place for a while: fill up and continue to
    the cheapest stop in range.
    """
    if total_miles <= 0:
        return FuelPlan()
    nodes, fuel_at_start = _build_nodes(candidates, total_miles, max_range_miles, start_window_miles)
    capacity = max_range_miles / mpg
    fuel = 0.0 if fuel_at_start else nodes[1].mile / mpg
    plan = FuelPlan(prefueled_gallons=fuel)

    i, last = 0, len(nodes) - 1
    while i < last:
        here = nodes[i]
        arrival = fuel
        reach = here.mile + max_range_miles + EPS
        cheaper, j = None, i + 1
        while j <= last and nodes[j].mile <= reach:
            if nodes[j].price < here.price:
                cheaper = j
                break
            j += 1

        if cheaper is not None:
            needed = (nodes[cheaper].mile - here.mile) / mpg
            if needed - fuel > EPS:  # here.price is finite: the gap check guarantees it
                plan.add(here.candidate, needed - fuel, arrival)
                fuel = needed
            fuel -= needed
            i = cheaper
            continue

        if np.isfinite(here.price) and capacity - fuel > EPS:
            plan.add(here.candidate, capacity - fuel, arrival)
            fuel = capacity
        nxt = min(range(i + 1, j), key=lambda k: (nodes[k].price, -nodes[k].mile))
        fuel -= (nodes[nxt].mile - here.mile) / mpg
        i = nxt
    return plan
