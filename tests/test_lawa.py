import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "report"))

import build_report  # noqa: E402
import lawa  # noqa: E402

# Trimmed from a LAWA "Can I swim here?" site page.
PAGE = """
<div class="swim-site--grade" data-grade-dashboard="24262"> <div class="grades"> <div id="gradeToggleA" class="grade-icon-caption">
<div class="grade-icon grade-icon--size-header risk-medium-weekly"> <span class="grade-icon--bg icon-round"></span></div>
<span class="grade-icon--label"><span>Caution advised <a href="#" data-wall-toggle data-href="#why-this-status">Why this status?</a>
</span></span> </div> </div> <div class="clearfix"></div> <div class="summary pt-s" id="sample-date">
<p>Predicted water quality<br>6:15 am today</p>
"""


class Parsing(unittest.TestCase):
    def test_parses_status_level_and_basis(self):
        self.assertEqual(lawa.parse_site_page(PAGE), {
            "page_id": "24262", "status": "Caution advised", "level": "medium",
            "basis": "Predicted water quality 6:15 am today"})

    def test_unrecognised_page_returns_none(self):
        self.assertIsNone(lawa.parse_site_page("<html>changed layout</html>"))

    def test_risk_levels(self):
        self.assertEqual(lawa.risk_level("risk-low-weekly"), "low")
        self.assertEqual(lawa.risk_level("risk-high"), "high")
        self.assertEqual(lawa.risk_level("risk-nodata"), "unknown")

    def test_grade(self):
        body = '{"dataPoints":"79.000","hazenResult":"46","cssClass":"risk-low","rating":"Good"}'
        self.assertEqual(lawa.parse_grade(body), {"grade": "Good", "hazen95_enterococci": 46})

    def test_no_grade(self):
        self.assertIsNone(lawa.parse_grade('{"hazenResult":"","rating":"N/A"}'))


class Report(unittest.TestCase):
    def test_shared_lawa_site_is_fetched_once(self):
        calls = []

        def fake(cfg):
            calls.append(cfg["path"])
            return {"name": cfg["name"], "status": "Suitable for swimming", "level": "low"}

        sites = [{"id": "a", "lawa": {"name": "X", "path": "/x", "distance_km": 0.2}},
                 {"id": "b", "lawa": {"name": "X", "path": "/x", "distance_km": 0.6}},
                 {"id": "c"}]
        wq = build_report.water_quality(sites, "2026-12-09T07:00:00+13:00", fake)
        self.assertEqual(calls, ["/x"])
        self.assertEqual((wq["a"]["distance_km"], wq["b"]["distance_km"]), (0.2, 0.6))
        self.assertNotIn("c", wq)


if __name__ == "__main__":
    unittest.main()
