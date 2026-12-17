# Project instructions

## Environments

| Environment | Page | Updated by |
|---|---|---|
| Dev | Claude artifact: <https://claude.ai/artifact/JLjUdsydeUmfBLyo1NbMEE> (slug `8c6caa79-203d-4b4b-8076-80e9c1fe5fef`, private to the owner) | Claude, from the feature branch |
| Prod | GitHub Pages: <https://etoews.github.io/wellington-dive-site-conditions/> | `schedule/run_report.py`, from `main` only |

- Publish page changes to dev for review before they are merged. Republish the same artifact; never create a second one.
- Dev holds `index.html`, `data/reports.json` and `data/map.json` from `site/`. Build its `reports.json` with `--out` pointing outside the repo, so a preview never changes the tracked data.
- Never publish a feature branch to prod. Prod changes only after the branch is merged into `main`.
