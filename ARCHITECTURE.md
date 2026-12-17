# Architecture

```mermaid
flowchart LR
  OM[Open-Meteo<br/>Marine + Forecast APIs] --> B[report/build_report.py]
  S[sites.json<br/>site profiles] --> B
  LAWA[LAWA Can I swim here?<br/>site pages + grade endpoint] --> LW[report/lawa.py] --> B
  B --> SC[report/scoring.py<br/>pure rules]
  SC --> B
  B -->|append weekend| R[site/data/reports.json]
  LD[launchd<br/>Wed–Fri noon] --> RR[schedule/run_report.py] --> B
  RR -->|commit and push| GH[GitHub main]
  GH -->|site/ copied to gh-pages| A[GitHub Pages]
  OSM[OpenStreetMap coastline<br/>one-off extract] --> M[tools/build_map.py] --> MJ[site/data/map.json]
  R --> P[site/index.html]
  MJ --> P
  P --> GH
```

## Components

| Path | Role |
|---|---|
| `sites.json` | Site profiles: location, depth, level, direction the shore faces, swell exposure (direction, width, factor), runoff sensitivity and catchment point, and the open-water point used for swell and tide. |
| `report/scoring.py` | Pure scoring rules, with no I/O. Everything tunable lives here. |
| `report/lawa.py` | Reads each mapped LAWA site's current swimming status and long-term grade. LAWA has no documented API, so it parses the public site page and calls the grade endpoint that page uses. On any failure it records "Unavailable" and the report still builds. |
| `report/build_report.py` | Fetches forecasts, scores each site for Saturday and Sunday, writes the summary, and appends to `reports.json`. Logs each fetch, each site's score and the outcome. |
| `schedule/run_report.py` | The scheduled run: checks that `main` is clean and level with GitHub, runs the tests, builds the report, then commits and pushes only `reports.json`. It then publishes: it commits the `site/` tree from `origin/main` to `gh-pages`, so unpushed work can never be published, and polls the live page until every file matches. Logs each step and shows a macOS notification with the outcome. |
| `schedule/install.py` | Writes and loads the `launchd` job, with this machine's paths. Output goes to `logs/report.log`, which Git ignores. |
| `tools/build_map.py` | Turns an OSM coastline extract into simplified land polygons, clipped to the map's bounding box. |
| `site/index.html` | The page. Loads both JSON files and renders the summary, map and table. Draws two map views from the same coastline (south coast and harbour; Whitireia Park) and numbers sites in `sites.json` order, so past reports renumber consistently. Makes no calls to other hosts. |
| `tests/` | Unit tests for the scoring rules, weekend selection, append behaviour, LAWA parsing, map assembly and the scheduled run's guards and publishing. |

## Forecast inputs

- **Swell** comes from one open-water model point per area (Cook Strait for the south coast and harbour, offshore Tītahi Bay for Porirua), not the nearest grid cell. The marine model can't resolve the harbour or small bays, so each site's exposure scales open-water swell down to the site.
- **Wind and gusts** come from the weather model at the site.
- **Rain** comes from the weather model at the site's catchment point (for example the Hutt River catchment for harbour sites), summed over the 72 hours before 8am.
- **Swimming water quality** comes from LAWA's "Can I swim here?" status for the nearest monitored beach (`lawa` in `sites.json`), captured at issue time. It is shown in the table and **never scored**. Whitireia Park has no monitored beach of its own, so it uses Plimmerton South Beach, 1.2 km across the harbour entrance.
- **Tide** turns are local maxima and minima of the marine model's hourly sea level at the open-water point, so they are accurate to about an hour.

## Scoring (rules-v2)

Each site has two windows a day, 8am–12pm and 12pm–4pm (`WINDOWS` in `report/scoring.py`). Each hour in them scores 100 minus penalties:

| Penalty | Driven by | Max |
|---|---|---|
| Surge | Swell reaching the site × period ÷ 10, ×1.4 at shallow sites | 70 |
| Onshore wind | Wind component blowing onto the shore | 40 |
| Strong wind | Wind speed from any direction above 18 kn | 40 |
| Gusts | Gusts above 30 kn | 40 |
| Swell history | Peak surge in the 72 hours before the day, because visibility lags swell | 25 |
| Rain runoff | 72-hour catchment rain × site sensitivity | 30 |

A window's score is the mean of its hours: Good 75+, Fair 55–74, Poor 35–54, otherwise Not recommended. Where the swell-history and runoff penalties together make visibility likely poor, both windows are capped at 70 (Fair). The better window sets the site's score and rating for the day, which the map and summary use; the earlier one wins a tie. The thresholds are uncalibrated first estimates.

The page's "How the ratings work" section has a hand-drawn diagram of these rules. When the rules change, update the diagram with them.

## Data file

`site/data/reports.json` holds the schema version, sources, site profiles and an array of reports in weekend order. Each report holds the issue time, the weekend dates, the rules version, a structured summary, per site the LAWA water quality at issue time, and per site per day: score, rating, best window, visibility outlook, daily conditions, day penalties, tide turns, hourly scores and the two windows. Each window holds its score, rating, reasons, the metrics at its middle and its swell and wind penalties. Reports are keyed by Saturday's date, and a rerun replaces that key.

Reports with `rules_version` `rules-v1` rated a single best three-hour window between 7am and 6pm and have no `windows`. The page shows them with one window column.
