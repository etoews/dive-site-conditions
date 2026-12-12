"""Build, commit and push the weekend report, then publish the page. launchd runs this; see install.py."""
import argparse
import datetime as dt
import hashlib
import json
import logging
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORTS = "site/data/reports.json"
NZ = ZoneInfo("Pacific/Auckland")
RUN_DAYS = (2, 3, 4)  # Wednesday to Friday
FETCH_TRIES = 5
FETCH_WAIT_S = 30
PAGES_REF = "refs/heads/gh-pages"
PAGE_URL = "https://etoews.github.io/wellington-dive-site-conditions/"
LIVE_TIMEOUT_S = 900
LIVE_WAIT_S = 15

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


def site_files():
    """Each published file's path and Git blob hash, from site/ on origin/main. Dotfiles only configure Pages."""
    files = {}
    for line in run("git", "ls-tree", "-r", "origin/main:site", capture=True).splitlines():
        meta, path = line.split("\t", 1)
        if not path.startswith("."):
            files[path] = meta.split()[2]
    return files


def is_live(path, blob):
    """Whether the public site serves exactly this file."""
    url = f"{PAGE_URL}{path}?v={blob[:12]}-{int(time.time())}"  # a fresh query avoids cached copies
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            body = r.read()
    except (urllib.error.URLError, TimeoutError) as e:
        log.info("%s is not available yet: %s", path, e)
        return False
    return hashlib.sha1(b"blob %d\0" % len(body) + body, usedforsecurity=False).hexdigest() == blob


def wait_until_live():
    waiting = site_files()
    deadline = time.monotonic() + LIVE_TIMEOUT_S
    while True:
        waiting = {path: blob for path, blob in waiting.items() if not is_live(path, blob)}
        if not waiting:
            log.info("live: %s", PAGE_URL)
            return
        if time.monotonic() > deadline:
            raise Stop(f"pushed, but the page was not live after {LIVE_TIMEOUT_S // 60} minutes: {', '.join(waiting)}")
        time.sleep(LIVE_WAIT_S)


def publish():
    """Make gh-pages hold exactly site/ from origin/main, then wait for GitHub Pages to serve it.

    Builds the commit straight from main's tree, so nothing uncommitted or unpushed can be published.
    """
    tree = run("git", "rev-parse", "origin/main:site", capture=True)
    source = run("git", "rev-parse", "--short", "origin/main", capture=True)
    parent = run("git", "ls-remote", "origin", PAGES_REF, capture=True).split("\t")[0]
    if parent:
        run("git", "fetch", "origin", PAGES_REF)
    if parent and run("git", "rev-parse", f"{parent}^{{tree}}", capture=True) == tree:
        log.info("gh-pages already matches main")
    else:
        commit = run("git", "commit-tree", tree, *(["-p", parent] if parent else []),
                     "-m", f"Publish site/ from {source}", capture=True)
        run("git", "push", "origin", f"{commit}:{PAGES_REF}")
    wait_until_live()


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
    publish()
    notify(f"{message}: published")


def check():
    """Exercise everything a real run needs without changing the repo or the remote."""
    run(sys.executable, "-m", "unittest", "discover", "-s", "tests")
    run(sys.executable, "report/build_report.py", "--dry-run", capture=True)
    fetch()
    run("git", "push", "--dry-run", "origin", "origin/main:refs/heads/main")
    wait_until_live()
    log.info("check passed")


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="test the set-up without committing or pushing")
    mode.add_argument("--publish", action="store_true", help="publish the page from main without building a report")
    args = ap.parse_args(argv)
    started = time.monotonic()
    try:
        if args.check:
            check()
        elif args.publish:
            fetch()
            publish()
        else:
            report(dt.datetime.now(NZ).date())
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
