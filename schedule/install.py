"""Install, check or remove the launchd job that runs run_report.py."""
import argparse
import os
import plistlib
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABEL = "dev.etoews.wellington-dive-site-conditions"
PYTHON = "/opt/homebrew/bin/python3"
LOG = os.path.join(ROOT, "logs", "report.log")


def job(label=LABEL, check=False):
    doc = {
        "Label": label,
        "ProgramArguments": [PYTHON, os.path.join(ROOT, "schedule", "run_report.py")] + (["--check"] if check else []),
        "WorkingDirectory": ROOT,
        "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/bin:/bin", "PYTHONUNBUFFERED": "1"},
        "StandardOutPath": LOG,
        "StandardErrorPath": LOG,
    }
    if check:
        doc["RunAtLoad"] = True
    else:
        # launchd counts Sunday as 0, so 3 to 5 is Wednesday to Friday.
        doc["StartCalendarInterval"] = [{"Weekday": d, "Hour": 12, "Minute": 0} for d in (3, 4, 5)]
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="run the set-up check once under launchd")
    mode.add_argument("--remove", action="store_true", help="remove the scheduled job")
    args = ap.parse_args(argv)

    label = LABEL + (".check" if args.check else "")
    domain = f"gui/{os.getuid()}"
    # The check job is temporary, so keep it out of LaunchAgents, which loads at login.
    folder = os.path.join(ROOT, "logs") if args.check else os.path.expanduser("~/Library/LaunchAgents")
    path = os.path.join(folder, label + ".plist")
    subprocess.run(["launchctl", "bootout", f"{domain}/{label}"], check=False, stderr=subprocess.DEVNULL)
    if args.remove:
        if os.path.exists(path):
            os.remove(path)
        print(f"Removed {label}")
        return 0
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(path, "wb") as f:
        plistlib.dump(job(label, args.check), f)
    subprocess.run(["launchctl", "bootstrap", domain, path], check=True)
    print(f"{'Started' if args.check else 'Installed'} {label}; log: {LOG}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
