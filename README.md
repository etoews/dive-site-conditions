# The Wellington Dive Site Conditions Report

A weekly forecast of weekend diving conditions at seven Wellington dive sites, published as a claude.ai artifact. Each Wednesday's run appends a report for the coming Saturday and Sunday, and the Thursday and Friday runs refresh it. Past weekends stay in the data.

The page shows, from top to bottom:

1. **Summary**: the better day, wind, gusts and Cook Strait swell for each day, how many sites rate Good, and the best bet.
2. **Map**: each site numbered and coloured by rating, in one large view of the south coast and harbour and a small view of Whitireia Park. A Saturday/Sunday toggle switches the map and table.
3. **Table**: per site, the rating and score, best three-hour window with hourly scores, swell reaching the site, wind, visibility outlook, three-day rain in the site's catchment, swimming water quality from LAWA (for information, not scored), approximate tide turns, water temperature, and the reasons behind the rating.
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

To view the page locally: `cd site && python3 -m http.server`, then open <http://localhost:8000>.

## Schedule

On a Mac, a `launchd` job builds the report at noon on Wednesday, Thursday and Friday, then commits `site/data/reports.json` to `main` and pushes it. It does not publish the artifact.

```sh
python3 schedule/install.py --check    # test the set-up once under launchd; commits and pushes nothing
python3 schedule/install.py            # install or update the job
python3 schedule/install.py --remove   # remove it
tail -f logs/report.log                # follow the log
```

It needs Homebrew's Python at `/opt/homebrew/bin/python3` and saved Git credentials that can push. If you move the repo, install it again.

A run stops without building if the repo is not on `main`, or if `main` has uncommitted or unpushed changes or has diverged from GitHub. It also stops if a test fails. A macOS notification and the log say why. If the Mac is asleep at noon, the job runs when it wakes; if that is after Friday, it skips. If the Mac is shut down at noon, that run is missed.

## Publishing

The artifact (slug `8c6caa79-203d-4b4b-8076-80e9c1fe5fef`, <https://claude.ai/artifact/JLjUdsydeUmfBLyo1NbMEE>) is published from `site/`: `index.html`, `data/reports.json` and `data/map.json`. After each run, republish `data/reports.json` from an interactive Claude Code session. Unattended runs (`claude -p`) have no artifact tools.

## Data and licences

The code is under the [MIT licence](LICENSE). The data keeps its sources' terms:

- Forecasts: [Open-Meteo](https://open-meteo.com/) Marine and Forecast APIs, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Swimming water quality: [LAWA (Land, Air, Water Aotearoa)](https://www.lawa.org.nz/explore-data/swimming/) "Can I swim here?", for the nearest monitored beach to each site. Wellington statuses are Greater Wellington's hourly predictions, captured when the report is issued. [LAWA's terms](https://www.lawa.org.nz/terms/) allow non-commercial use that credits LAWA and the partner council (Greater Wellington).
- Coastline: © OpenStreetMap contributors, [ODbL](https://www.openstreetmap.org/copyright).

The ratings are a guide, not a go/no-go. Check conditions at the site and dive within your training.
