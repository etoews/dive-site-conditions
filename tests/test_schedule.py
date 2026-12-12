import datetime as dt
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "schedule"))
import install  # noqa: E402
import run_report  # noqa: E402

WED = dt.date(2026, 12, 16)


class CommitMessage(unittest.TestCase):
    def test_first_run_forecasts_and_later_runs_reforecast(self):
        self.assertEqual(run_report.commit_message(WED, False), "Forecast the 19–20 December weekend (Wednesday run)")
        self.assertEqual(run_report.commit_message(WED + dt.timedelta(days=2), True),
                         "Reforecast the 19–20 December weekend (Friday run)")

    def test_weekend_across_two_months(self):
        self.assertEqual(run_report.commit_message(dt.date(2027, 1, 27), False),
                         "Forecast the 30–31 January weekend (Wednesday run)")
        self.assertEqual(run_report.commit_message(dt.date(2027, 7, 28), False),
                         "Forecast the 31 July – 1 August weekend (Wednesday run)")


class Guards(unittest.TestCase):
    def sync(self, answers):
        """Run sync_main with canned git output; return the commands it ran."""
        calls = []

        def fake(*cmd, capture=False):
            calls.append(cmd)
            return answers.get(cmd[1], "")
        with mock.patch.object(run_report, "run", fake):
            run_report.sync_main()
        return calls

    def test_clean_main_passes(self):
        self.assertIn(("git", "merge", "--ff-only", "origin/main"), self.sync({"branch": "main"}))

    def test_stops_off_main_when_dirty_or_unpushed(self):
        for answers in ({"branch": "feat/x"}, {"branch": ""}, {"branch": "main", "status": " M a"},
                        {"branch": "main", "rev-list": "abc"}):
            with self.subTest(answers), self.assertRaises(run_report.Stop):
                self.sync(answers)

    def test_late_run_on_saturday_does_nothing(self):
        with mock.patch.object(run_report, "run") as run:
            run_report.report(dt.date(2026, 12, 19))
        run.assert_not_called()

    def test_failed_tests_stop_before_build_and_push(self):
        calls = []

        def fake(*cmd, capture=False):
            calls.append(cmd)
            if "unittest" in cmd:
                raise run_report.Stop("tests failed")
        with mock.patch.object(run_report, "run", fake), mock.patch.object(run_report, "sync_main"):
            with self.assertRaises(run_report.Stop):
                run_report.report(WED)
        self.assertEqual(len(calls), 1)


class Publish(unittest.TestCase):
    def publish(self, pages_tree):
        calls = []

        def fake(*cmd, capture=False):
            calls.append(cmd)
            if cmd[1] == "ls-remote":
                return "old\trefs/heads/gh-pages" if pages_tree else ""
            return {("git", "rev-parse", "origin/main:site"): "tree1", ("git", "rev-parse", "old^{tree}"): pages_tree,
                    ("git", "rev-parse", "--short", "origin/main"): "abc1234"}.get(cmd, "new")
        with mock.patch.object(run_report, "run", fake), mock.patch.object(run_report, "wait_until_live") as wait:
            run_report.publish()
        wait.assert_called_once()
        return calls

    def test_first_publish_starts_the_branch(self):
        calls = self.publish(None)
        self.assertIn(("git", "commit-tree", "tree1", "-m", "Publish site/ from abc1234"), calls)
        self.assertIn(("git", "push", "origin", "new:refs/heads/gh-pages"), calls)

    def test_changed_site_adds_a_commit_and_never_forces(self):
        calls = self.publish("tree0")
        self.assertIn(("git", "commit-tree", "tree1", "-p", "old", "-m", "Publish site/ from abc1234"), calls)
        self.assertFalse([c for c in calls if "--force" in c or "-f" in c])

    def test_unchanged_site_is_not_pushed(self):
        self.assertFalse([c for c in self.publish("tree1") if "push" in c])

    def test_live_only_when_the_bytes_match(self):
        blob = "ce013625030ba8dba906f756967f9e9ca394464a"  # git hash-object of b"hello\n"
        for body, live in ((b"hello\n", True), (b"old\n", False)):
            with self.subTest(body), mock.patch("urllib.request.urlopen") as get:
                get.return_value.__enter__.return_value.read.return_value = body
                self.assertEqual(run_report.is_live("data/reports.json", blob), live)

    def test_stops_if_the_page_never_goes_live(self):
        with mock.patch.object(run_report, "site_files", return_value={"index.html": "x"}), \
                mock.patch.object(run_report, "is_live", return_value=False), \
                mock.patch.object(run_report, "LIVE_TIMEOUT_S", -1):
            with self.assertRaises(run_report.Stop):
                run_report.wait_until_live()


class Job(unittest.TestCase):
    def test_runs_at_noon_wednesday_to_friday(self):
        self.assertEqual([(d["Weekday"], d["Hour"], d["Minute"]) for d in install.job()["StartCalendarInterval"]],
                         [(3, 12, 0), (4, 12, 0), (5, 12, 0)])

    def test_check_job_is_not_scheduled(self):
        self.assertNotIn("StartCalendarInterval", install.job(check=True))


if __name__ == "__main__":
    unittest.main()
