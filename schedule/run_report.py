"""Build, commit and push the weekend report. launchd runs this; see install.py.

Does not publish the artifact: unattended Claude Code has no artifact tools.
"""
import argparse
import datetime as dt
import json
import logging
import os
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORTS = "site/data/reports.json"
NZ = ZoneInfo("Pacific/Auckland")
RUN_DAYS = (2, 3, 4)  # Wednesday to Friday
FETCH_TRIES = 5
FETCH_WAIT_S = 30

log = logging.getLogger("run_report")


class Stop(Exception):
    """The run can't safely continue."""


def run(*cmd, capture=False):
    log.info("running: %s", " ".join(cmd))
    try:
        done = subprocess.run(cmd, cwd=ROOT, check=True, text=True, timeout=600, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE if capture else None,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.CalledProcessError as e:
        raise Stop(f"{' '.join(cmd)} failed with exit code {e.returncode}") from e
    except subprocess.TimeoutExpired as e:
        raise Stop(f"{' '.join(cmd)} timed out") from e
    return done.stdout.strip() if capture else None


def fetch():
    """Fetch main, retrying because the network may not be up just after the Mac wakes."""
    for attempt in range(1, FETCH_TRIES + 1):
        try:
            return run("git", "fetch", "origin", "main")
        except Stop:
            if attempt == FETCH_TRIES:
                raise
            log.warning("fetch attempt %d of %d failed; retrying in %ds", attempt, FETCH_TRIES, FETCH_WAIT_S)
            time.sleep(FETCH_WAIT_S)


def sync_main():
    """Make sure the run starts from exactly what is on origin/main, so it pushes only its own commit."""
    branch = run("git", "branch", "--show-current", capture=True)
    if branch != "main":
        raise Stop(f"the repo is on {branch or 'a detached commit'}, not main")
    if run("git", "status", "--porcelain", "--untracked-files=no", capture=True):
        raise Stop("main has uncommitted changes")
    fetch()
    run("git", "merge", "--ff-only", "origin/main")
    if run("git", "rev-list", "origin/main..HEAD", capture=True):
        raise Stop("main has unpushed commits; push them first")


def weekend_ids():
    with open(os.path.join(ROOT, REPORTS), encoding="utf-8") as f:
        return {r["id"] for r in json.load(f)["reports"]}


def next_saturday(day):
    """The Saturday after a Wednesday-to-Friday run day."""
    return day + dt.timedelta(days=5 - day.weekday())


def commit_message(today, existed):
    sat = next_saturday(today)
    sun = sat + dt.timedelta(days=1)
    days = f"{sat.day}–{sun.day} {sun:%B}" if sat.month == sun.month else f"{sat.day} {sat:%B} – {sun.day} {sun:%B}"
    return f"{'Reforecast' if existed else 'Forecast'} the {days} weekend ({today:%A} run)"


def notify(message):
    """Show a macOS notification. The message goes in as an argument, never as script text."""
    script = 'on run argv\ndisplay notification (item 1 of argv) with title "Dive report"\nend run'
    try:
        subprocess.run(["/usr/bin/osascript", "-e", script, message], check=False, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        log.warning("could not show a notification", exc_info=True)


def report(today):
    if today.weekday() not in RUN_DAYS:
        log.info("skipped: %s is not a run day (a missed run that started on wake)", today)
        return
    sync_main()
    run(sys.executable, "-m", "unittest", "discover", "-s", "tests")
    before = weekend_ids()
    run(sys.executable, "report/build_report.py", "--date", today.isoformat())
    message = commit_message(today, next_saturday(today).isoformat() in before)
    run("git", "commit", "-m", message, "--", REPORTS)
    run("git", "push", "origin", "main")
    log.info("pushed: %s", message)
    notify(f"{message}: pushed. The artifact still needs publishing.")


def check():
    """Exercise everything a real run needs without changing the repo or the remote."""
    run(sys.executable, "-m", "unittest", "discover", "-s", "tests")
    run(sys.executable, "report/build_report.py", "--dry-run", capture=True)
    fetch()
    run("git", "push", "--dry-run", "origin", "origin/main:refs/heads/main")
    log.info("check passed")


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="test the set-up without committing or pushing")
    args = ap.parse_args(argv)
    started = time.monotonic()
    try:
        check() if args.check else report(dt.datetime.now(NZ).date())
    except Stop as e:
        log.error("stopped: %s", e)
        notify(f"Run stopped: {e}")
        return 1
    except Exception:
        log.exception("run failed")
        notify("Run failed. See logs/report.log")
        return 1
    log.info("finished in %.1fs", time.monotonic() - started)
    return 0


if __name__ == "__main__":
    sys.exit(main())
