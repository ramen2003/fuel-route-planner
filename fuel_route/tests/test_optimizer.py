import random

from django.test import SimpleTestCase

from fuel_route.services.optimizer import Candidate, NoFeasiblePlan, cheapest_plan, plan_fuel_stops


def stations(*pairs):
    return [Candidate(mile, price, ref=f"s{i}") for i, (mile, price) in enumerate(pairs)]


class CheapestPlanTests(SimpleTestCase):
    def test_short_trip_buys_only_what_it_needs_at_the_start(self):
        plan = cheapest_plan(stations((0, 3.0), (100, 2.0)), total_miles=80)
        self.assertEqual(len(plan.purchases), 1)
        self.assertAlmostEqual(plan.purchases[0].gallons, 8.0)
        self.assertAlmostEqual(plan.total_cost, 24.0)

    def test_buys_just_enough_to_reach_a_cheaper_station(self):
        plan = cheapest_plan(stations((0, 4.0), (100, 3.0)), total_miles=300)
        self.assertEqual([round(p.gallons, 6) for p in plan.purchases], [10.0, 20.0])
        self.assertAlmostEqual(plan.total_cost, 10 * 4.0 + 20 * 3.0)

    def test_fills_up_at_the_cheapest_station_in_range(self):
        # Cheap at the start, expensive later: fill the tank at the start.
        plan = cheapest_plan(stations((0, 2.0), (400, 5.0)), total_miles=700)
        self.assertAlmostEqual(plan.purchases[0].gallons, 50.0)
        self.assertAlmostEqual(plan.purchases[1].gallons, 20.0)
        self.assertAlmostEqual(plan.total_cost, 50 * 2.0 + 20 * 5.0)

    def test_total_gallons_matches_distance(self):
        plan = cheapest_plan(stations((0, 3.1), (250, 2.9), (480, 3.3), (700, 2.8), (1100, 3.0)), total_miles=1400)
        self.assertAlmostEqual(plan.total_gallons, 140.0)

    def test_gap_longer_than_range_is_infeasible(self):
        with self.assertRaises(NoFeasiblePlan):
            cheapest_plan(stations((0, 3.0), (600, 3.0)), total_miles=900)

    def test_no_station_near_start_means_just_enough_fuel_to_reach_the_first(self):
        for solver in (cheapest_plan, plan_fuel_stops):
            plan = solver(stations((100, 3.0), (300, 3.5)), total_miles=600)
            self.assertAlmostEqual(plan.prefueled_gallons, 10.0)
            self.assertAlmostEqual(plan.total_gallons, 50.0)  # bought at mile 100, enough to finish
            self.assertEqual(plan.purchases[0].fuel_on_arrival, 0.0)

    def test_cheapest_station_near_start_is_used_first(self):
        plan = cheapest_plan(stations((2, 3.5), (10, 3.2), (14, 3.9)), total_miles=100)
        self.assertEqual(plan.purchases[0].candidate.ref, "s1")


class StopPenaltyPlanTests(SimpleTestCase):
    def test_matches_greedy_without_penalty(self):
        rng = random.Random(7)
        for _ in range(40):
            total = rng.uniform(200, 2500)
            miles = sorted(rng.uniform(0, total) for _ in range(rng.randint(10, 80)))
            cands = stations((0.0, rng.uniform(2.7, 4.2)), *[(m, rng.uniform(2.7, 4.2)) for m in miles])
            try:
                exact = cheapest_plan(cands, total_miles=total)
            except NoFeasiblePlan:
                continue
            dp = plan_fuel_stops(cands, total_miles=total, stop_penalty=0)
            # 0.1-gallon steps: allow a few cents of rounding.
            self.assertAlmostEqual(dp.total_cost, exact.total_cost, delta=0.5)
            self.assertAlmostEqual(dp.total_gallons, exact.total_gallons, delta=0.11)

    def test_penalty_removes_tiny_top_ups(self):
        # A cent-cheaper station 100 miles on: strict optimum stops twice to save $0.30.
        cands = stations((0, 3.00), (100, 2.99))
        strict = cheapest_plan(cands, total_miles=400)
        practical = plan_fuel_stops(cands, total_miles=400, stop_penalty=5)
        self.assertEqual(len(strict.purchases), 2)
        self.assertEqual(len(practical.purchases), 1)
        self.assertLessEqual(practical.total_cost - strict.total_cost, 5)

    def test_penalty_keeps_stops_that_save_real_money(self):
        cands = stations((0, 4.50), (50, 2.50))
        plan = plan_fuel_stops(cands, total_miles=450, stop_penalty=5)
        self.assertEqual(len(plan.purchases), 2)
        self.assertAlmostEqual(plan.purchases[0].gallons, 5.0)

    def test_never_exceeds_tank_or_runs_dry(self):
        cands = stations((0, 3.3), (120, 3.1), (390, 2.9), (610, 3.4), (850, 2.8), (1200, 3.0))
        plan = plan_fuel_stops(cands, total_miles=1500, stop_penalty=3)
        for p in plan.purchases:
            self.assertGreaterEqual(p.fuel_on_arrival, -1e-6)
            self.assertLessEqual(p.fuel_on_arrival + p.gallons, 50 + 1e-6)
        self.assertAlmostEqual(plan.total_gallons, 150.0, delta=0.11)

    def test_infeasible_route_raises(self):
        with self.assertRaises(NoFeasiblePlan):
            plan_fuel_stops(stations((0, 3.0), (520, 3.0)), total_miles=800, stop_penalty=5)

    def test_zero_distance(self):
        self.assertEqual(plan_fuel_stops([], total_miles=0).total_cost, 0)
