# The Wellington Dive Site Conditions Report

Python 3.11+ using only the standard library, and one static page with no build step. README.md covers running and scheduling; read ARCHITECTURE.md before changing the data flow or scoring.

## Tests and preview

There is no CI or linter. The scheduled run tests `main` before it builds, so a failing test on `main` stops the forecast.

```sh
python3 -m unittest discover -s tests           # all tests
python3 -m unittest tests.test_scoring.Windows  # one class

# Preview: copy site/ first, so past weekends are kept and the repo's data stays unchanged
cp -R site "$SCRATCH/preview"
python3 report/build_report.py --out "$SCRATCH/preview/data/reports.json"
python3 -m http.server 8766 --bind 127.0.0.1 -d "$SCRATCH/preview"
```

Check page changes at phone, tablet and desktop widths, on the coming weekend and on the oldest one.

## Environments

| Environment | Page | Updated by |
|---|---|---|
| Dev | Claude artifact: <https://claude.ai/artifact/JLjUdsydeUmfBLyo1NbMEE> (private to the owner) | Claude, from the feature branch |
| Prod | GitHub Pages: <https://etoews.github.io/wellington-dive-site-conditions/> | `schedule/run_report.py`, from GitHub's `main` |

- Update dev for review before a page change is merged. Publish the preview's `index.html`, `data/reports.json` and `data/map.json` to that same artifact each time.
- Merging alone doesn't change prod. The next scheduled run publishes it, or `python3 schedule/run_report.py --publish` does when the user asks for it sooner.

## Scheduled run

`launchd` runs `schedule/run_report.py` from this checkout at noon, Wednesday to Friday.

- It stops unless the checkout is on a clean `main`, level with GitHub. End each piece of work by committing on the feature branch and switching back to `main`.
- It commits to `main`, so a branch still open at noon can no longer be fast-forwarded.
- It owns `site/data/reports.json`. Leave that file out of feature commits.

## Changing the rules or the data

- A change to scoring also needs, in the same commit: a new `RULES_VERSION`, the Scoring section of ARCHITECTURE.md, and the text and hand-drawn diagram under "How the ratings work" in `site/index.html`.
- A change to the shape of a report needs a new `SCHEMA_VERSION`.
- Past reports are never rescored or converted, so the page must keep displaying every older shape in `reports.json`.
- The page treats JSON values as untrusted: put them into HTML through `esc()` or `link()`.
