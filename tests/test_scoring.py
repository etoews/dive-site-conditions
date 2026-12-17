import datetime as dt
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "report"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build_map  # noqa: E402
import build_report  # noqa: E402
import scoring  # noqa: E402

SOUTH = {"faces_deg": 180, "swell": {"from_deg": 180, "half_width_deg": 80, "exposure": 1.0},
         "shallow": False, "runoff": {"sensitivity": 1.0, "label": "Test catchment"}}


def hour(swell=0.3, period=8, swell_from=180, wind=5, wind_from=0, gust=10):
    return {"time": "07:00", "swell_m": swell, "swell_period_s": period, "swell_from_deg": swell_from,
            "wind_kn": wind, "wind_from_deg": wind_from, "gust_kn": gust}


class Bearings(unittest.TestCase):
    def test_angle_diff_wraps(self):
        self.assertEqual(scoring.angle_diff(350, 10), 20)
        self.assertEqual(scoring.angle_diff(0, 180), 180)

    def test_compass(self):
        self.assertEqual(scoring.compass(0), "N")
        self.assertEqual(scoring.compass(359), "N")
        self.assertEqual(scoring.compass(200), "S")
        self.assertEqual(scoring.compass(None), "—")


class Exposure(unittest.TestCase):
    def test_swell_from_open_direction_reaches_site(self):
        self.assertAlmostEqual(scoring.effective_swell(2.0, 180, SOUTH), 2.0)

    def test_swell_from_behind_is_mostly_blocked(self):
        self.assertAlmostEqual(scoring.effective_swell(2.0, 0, SOUTH), 0.2)

    def test_longer_period_means_more_surge(self):
        self.assertGreater(scoring.surge_index(1.0, 14, False), scoring.surge_index(1.0, 7, False))

    def test_shallow_sites_feel_more_surge(self):
        self.assertGreater(scoring.surge_index(1.0, 10, True), scoring.surge_index(1.0, 10, False))

    def test_offshore_wind_has_no_onshore_component(self):
        self.assertEqual(scoring.onshore_wind(20, 0, 180), 0)
        self.assertAlmostEqual(scoring.onshore_wind(20, 180, 180), 20)


class Scores(unittest.TestCase):
    def test_calm_day_is_good(self):
        scored = scoring.hourly_scores(SOUTH, [hour()], 0)
        self.assertEqual(scoring.rating(scored[0]["score"]), "Good")

    def test_big_long_period_swell_is_not_recommended(self):
        scored = scoring.hourly_scores(SOUTH, [hour(swell=2.5, period=14)], 0)
        self.assertEqual(scoring.rating(scored[0]["score"]), "Not recommended")

    def test_gale_gusts_cost_more_than_breezy_gusts(self):
        breezy = scoring.hourly_scores(SOUTH, [hour(gust=30)], 0)[0]["score"]
        gale = scoring.hourly_scores(SOUTH, [hour(gust=55)], 0)[0]["score"]
        self.assertGreater(breezy, gale)

    def test_rain_penalty_scales_with_sensitivity(self):
        self.assertGreater(scoring.rain_penalty(30, 1.0), scoring.rain_penalty(30, 0.2))
        self.assertEqual(scoring.rain_penalty(None, 1.0), 0)

    def test_window_score_is_the_mean_capped_for_poor_visibility(self):
        window = [{"score": s} for s in (70, 80, 90, 100)]
        self.assertEqual(scoring.window_score(window, "Likely clear"), 85)
        self.assertEqual(scoring.window_score(window, "Likely poor"), scoring.POOR_VISIBILITY_CAP)
        self.assertEqual(scoring.window_score([{"score": 40}], "Likely poor"), 40)

    def test_drivers_skip_negligible_effects(self):
        scored = scoring.hourly_scores(SOUTH, [hour()] * 3, 0)
        self.assertEqual(scoring.drivers(SOUTH, scored, 1, 0, 0, 0.0),
                         ["No significant swell, onshore wind or runoff forecast"])

    def test_tide_turns(self):
        times = [f"2026-12-12T{h:02d}:00" for h in range(6)]
        turns = scoring.tide_turns(times, [0.1, 0.5, 0.2, -0.3, 0.0, 0.4])
        self.assertEqual([(t["type"], t["time"]) for t in turns], [("High", "01:00"), ("Low", "03:00")])


class FakeForecasts:
    """Hourly series for a diving day and the three days before it, with the wind set per hour of the day."""

    def __init__(self, day, wind_by_hour):
        start = dt.datetime.combine(day - dt.timedelta(days=3), dt.time())
        self.times = [(start + dt.timedelta(hours=h)).isoformat(timespec="minutes") for h in range(96)]
        self.wind = [wind_by_hour(h % 24) for h in range(96)]

    def marine(self, _):
        n = len(self.times)
        return {"time": self.times, "swell_wave_height": [0.2] * n, "swell_wave_period": [8] * n,
                "swell_wave_direction": [180] * n, "sea_level_height_msl": [0.0] * n,
                "sea_surface_temperature": [16.0] * n}

    def weather(self, _):
        n = len(self.times)
        return {"time": self.times, "wind_speed_10m": self.wind, "wind_direction_10m": [180] * n,
                "wind_gusts_10m": self.wind, "precipitation": [0.0] * n}


class Windows(unittest.TestCase):
    DAY = dt.date(2026, 12, 19)
    SITE = {**SOUTH, "id": "test", "marine_point": {}}

    def site_day(self, wind_by_hour):
        return build_report.site_day(self.SITE, self.DAY, FakeForecasts(self.DAY, wind_by_hour))

    def test_each_day_has_a_morning_and_an_afternoon_window(self):
        d = self.site_day(lambda h: 5)
        self.assertEqual([(w["start"], w["end"]) for w in d["windows"]], [("08:00", "12:00"), ("12:00", "16:00")])
        self.assertEqual([h["time"] for h in d["hourly"]], [f"{h:02d}:00" for h in range(8, 16)])

    def test_windows_are_scored_apart_and_the_better_one_sets_the_day(self):
        for name, wind, best in (("calm morning", lambda h: 5 if h < 12 else 30, 0),
                                 ("calm afternoon", lambda h: 30 if h < 12 else 5, 1)):
            with self.subTest(name):
                d = self.site_day(wind)
                good, bad = d["windows"][best], d["windows"][1 - best]
                self.assertEqual(good["rating"], "Good")
                self.assertEqual(bad["rating"], "Poor")
                self.assertEqual((good["metrics"]["wind_kn"], bad["metrics"]["wind_kn"]), (5, 30))
                self.assertIn("Strong S wind 30 kn", bad["drivers"])
                self.assertEqual((d["score"], d["rating"]), (good["score"], good["rating"]))
                self.assertEqual(d["best_window"], {"start": good["start"], "end": good["end"]})

    def test_morning_wins_a_tie(self):
        self.assertEqual(self.site_day(lambda h: 5)["best_window"]["start"], "08:00")

    def test_wind_outside_the_windows_is_ignored(self):
        d = self.site_day(lambda h: 5 if 8 <= h < 16 else 40)
        self.assertEqual([w["rating"] for w in d["windows"]], ["Good", "Good"])
        self.assertEqual(d["day"]["max_gust_kn"], 5)


class Weekend(unittest.TestCase):
    def test_wednesday_issue_covers_coming_weekend(self):
        sat, sun = build_report.next_weekend(dt.date(2026, 12, 9))
        self.assertEqual((sat, sun), (dt.date(2026, 12, 12), dt.date(2026, 12, 13)))

    def test_saturday_issue_looks_to_next_weekend(self):
        sat, _ = build_report.next_weekend(dt.date(2026, 12, 12))
        self.assertEqual(sat, dt.date(2026, 12, 19))

    def test_append_replaces_same_weekend_and_keeps_order(self):
        sites_doc = {"sites": [], "note": ""}
        doc, _ = build_report.append_report(None, {"id": "2026-12-19", "v": 1}, sites_doc)
        doc, _ = build_report.append_report(doc, {"id": "2026-12-12", "v": 1}, sites_doc)
        doc, replaced = build_report.append_report(doc, {"id": "2026-12-19", "v": 2}, sites_doc)
        self.assertTrue(replaced)
        self.assertEqual([(r["id"], r["v"]) for r in doc["reports"]], [("2026-12-12", 1), ("2026-12-19", 2)])


class Map(unittest.TestCase):
    BOX = (0.0, 0.0, 10.0, 10.0)

    def test_stitch_joins_ways_end_to_start(self):
        chains = build_map.stitch([[(0, 0), (1, 1)], [(1, 1), (2, 2)]])
        self.assertEqual(chains, [[(0, 0), (1, 1), (2, 2)]])

    def test_clip_chain_crossing_box(self):
        pieces = build_map.clip_chain([(-5, 5), (15, 5)], self.BOX)
        self.assertEqual(pieces, [[(0.0, 5.0), (10.0, 5.0)]])

    def test_assemble_keeps_land_on_left(self):
        # Coast running west to east along y=5: land (left of travel) is the northern half.
        ring = build_map.assemble([[(0.0, 5.0), (10.0, 5.0)]], self.BOX)[0]
        self.assertIn((10.0, 10.0), ring)
        self.assertIn((0.0, 10.0), ring)
        self.assertNotIn((0.0, 0.0), ring)


if __name__ == "__main__":
    unittest.main()
