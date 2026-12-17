# The Wellington Dive Site Conditions Report

**Read the report: <https://etoews.github.io/wellington-dive-site-conditions/>**

A forecast of weekend diving conditions at seven Wellington dive sites. Each Wednesday's run appends a report for the coming Saturday and Sunday, and the Thursday and Friday runs refresh it. Past weekends stay in the data.

The page shows, from top to bottom:

1. **Summary**: the better day, wind, gusts and Cook Strait swell for each day, how many sites rate Good, and the best bet.
2. **Map**: each site numbered and coloured by its rating for the day (its better window), in one large view of the south coast and harbour and a small view of Whitireia Park. A Saturday/Sunday toggle switches the map and table.
3. **Table**: per site, two windows (8am–12pm and 12pm–4pm), each with its rating, score, hourly scores, swell reaching the site, wind and the reasons behind the rating; then the visibility outlook, three-day rain in the site's catchment, swimming water quality from LAWA (for information, not scored), approximate tide turns and water temperature.
4. **Notes**: how the ratings work, with a diagram of the scoring algorithm, a reminder that the ratings are a guide, and the sources.

All the numbers come from `site/data/reports.json`, which the page loads. The page lists the sources at the bottom.

## Sites

| # | Site | Area |
|---|---|---|
| 1 | Ōwhiro Bay | South coast |
| 2 | Mermaid's Kitchen | South coast |
| 3 | Island Bay snorkel trail | South coast |
| 4 | Princess Bay | South coast |
| 5 | Scorching Bay | Harbour |
| 6 | Kau Bay | Harbour |
| 7 | Whitireia Park (Onehunga Bay) | Porirua |

The numbers on the map and table follow the order of `sites.json`, west to east along the south coast, then the harbour, then Porirua.

Each site's exposure (which swell and wind directions reach it, how much runoff affects it) is in `sites.json`. These are initial estimates: verify them with local divers and tune them against logged dives.

## Running it

Requires Python 3.11 or later. Standard library only.

```sh
# Build the report for the weekend after today (NZ time) and append it
python3 report/build_report.py

# Preview without writing
python3 report/build_report.py --dry-run

# Issue as if on a given date (the report covers the following Saturday and Sunday)
python3 report/build_report.py --date 2026-12-09

# Tests
python3 -m unittest discover -s tests

# Rebuild the map from an OpenStreetMap coastline extract (rarely needed)
python3 tools/build_map.py coastline-overpass.json site/data/map.json
```

Re-running for a weekend that already has a report replaces that weekend's report, so a failed or repeated run is safe.

Building by hand on `main` changes `site/data/reports.json`. Commit and push it, or discard it with `git restore site/data/reports.json`, or the next scheduled run will stop.

To view the page locally: `cd site && python3 -m http.server`, then open <http://localhost:8000>. If that port is in use, add another, such as `8001`.

## Schedule

On a Mac, a `launchd` job runs at noon on Wednesday, Thursday and Friday. It builds the report, commits `site/data/reports.json` to `main`, pushes it, publishes the page, and waits until the live page serves the new files.

```sh
python3 schedule/install.py --check    # test the set-up once under launchd; commits and pushes nothing
python3 schedule/install.py            # install or update the job
python3 schedule/install.py --remove   # remove it
tail -f logs/report.log                # follow the log
```

It needs Homebrew's Python at `/opt/homebrew/bin/python3` and saved Git credentials that can push. If you move the repo, install it again.

A run stops without building if the repo is not on `main`, or if `main` has uncommitted or unpushed changes or has diverged from GitHub. It also stops if a test fails. A macOS notification and the log say why; a successful run also shows a notification.

If the Mac is asleep at noon, the job runs when it wakes; if that is after Friday, it skips. If the Mac is shut down at noon, that run is missed.

## Publishing

GitHub Pages serves the `gh-pages` branch, which holds exactly what is in `site/` on `main`. The scheduled job updates it. To publish a page change without waiting for the next run, merge and push it to `main`, then:

```sh
python3 schedule/run_report.py --publish
```

Use the same command if a scheduled run pushed the report but failed to publish it. It publishes what is on GitHub's `main`, never uncommitted or unpushed work.

`install.py --check` compares the live page with `main`, so publish any merged page change first or the check fails after 15 minutes.

Don't commit to `gh-pages` by hand: the next publish replaces its contents.

To run your own copy, change `PAGE_URL` in `schedule/run_report.py`, push a `gh-pages` branch, and set the repo's Pages source to that branch's root folder.

## Data and licences

The code is under the [MIT licence](LICENSE). The data keeps its sources' terms:

- Forecasts: [Open-Meteo](https://open-meteo.com/) Marine and Forecast APIs, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Swimming water quality: [LAWA (Land, Air, Water Aotearoa)](https://www.lawa.org.nz/explore-data/swimming/) "Can I swim here?", for the nearest monitored beach to each site. Wellington statuses are Greater Wellington's hourly predictions, captured when the report is issued. [LAWA's terms](https://www.lawa.org.nz/terms/) allow non-commercial use that credits LAWA and the partner council (Greater Wellington).
- Coastline: © OpenStreetMap contributors, [ODbL](https://www.openstreetmap.org/copyright).

The ratings are a guide, not a go/no-go. Check conditions at the site and dive within your training.
