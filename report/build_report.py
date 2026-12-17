"""Fetch forecasts, score each dive site for the coming weekend, and append the report.

Usage:
  python3 report/build_report.py [--sites sites.json] [--out site/data/reports.json]
                                 [--date YYYY-MM-DD] [--dry-run]

--date is the issue date (NZ local); the report covers the next Saturday and Sunday
after it. Re-running for the same weekend replaces that weekend's report, so the
weekly job is safe to retry.
"""

import argparse
import datetime as dt
import json
import logging
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lawa  # noqa: E402
import scoring  # noqa: E402

log = logging.getLogger("build_report")

NZ = ZoneInfo("Pacific/Auckland")
MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
USER_AGENT = "wellington-dive-conditions-report/1.0"
SCHEMA_VERSION = 2  # 2: each day has fixed windows; rules-v1 reports keep a single best window
SOURCES = [
    {"name": "Open-Meteo Marine API", "url": "https://open-meteo.com/en/docs/marine-weather-api",
     "use": "Swell height, period and direction; sea level (tide); sea temperature", "licence": "CC BY 4.0", "licence_url": "https://creativecommons.org/licenses/by/4.0/"},
    {"name": "Open-Meteo Forecast API", "url": "https://open-meteo.com/en/docs",
     "use": "Wind, gusts and rainfall", "licence": "CC BY 4.0", "licence_url": "https://creativecommons.org/licenses/by/4.0/"},
    {"name": "LAWA (Land, Air, Water Aotearoa), Can I swim here?", "url": "https://www.lawa.org.nz/explore-data/swimming/",
     "use": "Swimming water quality status and long-term grade, for information only (not scored); "
            "Wellington statuses are Greater Wellington predictions", "licence": "LAWA terms: non-commercial use, crediting LAWA and Greater Wellington",
     "licence_url": "https://www.lawa.org.nz/terms/"},
]


def fetch_json(url, params, attempts=4):
    query = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": USER_AGENT})
    for i in range(attempts):
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.load(resp)
            log.info("fetched %s lat=%s lon=%s in %.1fs", url.split("/")[2], params["latitude"],
                     params["longitude"], time.monotonic() - started)
            return body
        except Exception as exc:  # network errors, HTTP errors, bad JSON
            wait = 2 ** i * 3
            log.warning("fetch failed (%s), attempt %d/%d, retrying in %ds", exc, i + 1, attempts, wait)
            if i == attempts - 1:
                raise
            time.sleep(wait)


class Forecasts:
    """Caches Open-Meteo responses by point so shared points are fetched once."""

    def __init__(self):
        self._cache = {}

    def _get(self, kind, lat, lon):
        key = (kind, lat, lon)
        if key not in self._cache:
            common = {"latitude": lat, "longitude": lon, "timezone": "Pacific/Auckland",
                      "past_days": 3, "forecast_days": 12}
            if kind == "marine":
                params = {**common, "hourly": "swell_wave_height,swell_wave_period,swell_wave_direction,"
                                              "sea_level_height_msl,sea_surface_temperature"}
                self._cache[key] = fetch_json(MARINE_URL, params)["hourly"]
            else:
                params = {**common, "wind_speed_unit": "kn",
                          "hourly": "wind_speed_10m,wind_direction_10m,wind_gusts_10m,precipitation"}
                self._cache[key] = fetch_json(WEATHER_URL, params)["hourly"]
        return self._cache[key]

    def marine(self, p):
        return self._get("marine", p["lat"], p["lon"])

    def weather(self, p):
        return self._get("weather", p["lat"], p["lon"])


def next_weekend(issue_date):
    """The Saturday and Sunday after the issue date (a Saturday or Sunday issue looks to the next weekend)."""
    ahead = (5 - issue_date.weekday()) % 7 or 7
    sat = issue_date + dt.timedelta(days=ahead)
    return sat, sat + dt.timedelta(days=1)


def _index(times):
    return {t: i for i, t in enumerate(times)}


def _sum_before(series, times, end_key, hours):
    idx = _index(times)
    if end_key not in idx:
        return None
    end = idx[end_key]
    vals = [v for v in series[max(0, end - hours) : end] if v is not None]
    return round(sum(vals), 1) if vals else None


def rate_window(site, window, start_h, end_h, visibility, hist_pen, rain_pen, rain_72h, max_surge_72h):
    """Score, reasons and mid-window conditions for one fixed window of scored hours."""
    mid = window[len(window) // 2]
    score = scoring.window_score(window, visibility)
    return {
        "start": f"{start_h:02d}:00",
        "end": f"{end_h:02d}:00",
        "score": score,
        "rating": scoring.rating(score),
        "drivers": scoring.drivers(site, window, hist_pen, rain_pen, rain_72h or 0, max_surge_72h),
        "metrics": {
            "swell_m": mid["swell_m"],
            "swell_period_s": mid["swell_period_s"],
            "swell_from_deg": mid["swell_from_deg"],
            "swell_at_site_m": round(mid["eff_swell_m"], 2) if mid["eff_swell_m"] is not None else None,
            "wind_kn": mid["wind_kn"],
            "gust_kn": mid["gust_kn"],
            "wind_from_deg": mid["wind_from_deg"],
            "onshore_kn": round(mid["onshore_kn"], 1) if mid["onshore_kn"] is not None else None,
        },
        "penalties": {
            "swell": round(sum(x["penalties"]["surge"] for x in window) / len(window), 1),
            "wind": round(sum(x["penalties"]["wind"] + x["penalties"]["strength"] + x["penalties"]["gust"]
                              for x in window) / len(window), 1),
        },
    }


def site_day(site, day, fc):
    marine, weather = fc.marine(site["marine_point"]), fc.weather(site)
    runoff = fc.weather(site["runoff"])
    mi, wi = _index(marine["time"]), _index(weather["time"])
    day_s = day.isoformat()

    def hour_row(h):
        key = f"{day_s}T{h:02d}:00"
        m, w = mi.get(key), wi.get(key)
        if m is None or w is None:
            raise ValueError(f"forecast does not reach {key} for {site['id']}")
        return {
            "time": key[11:16],
            "swell_m": marine["swell_wave_height"][m],
            "swell_period_s": marine["swell_wave_period"][m],
            "swell_from_deg": marine["swell_wave_direction"][m],
            "wind_kn": weather["wind_speed_10m"][w],
            "wind_from_deg": weather["wind_direction_10m"][w],
            "gust_kn": weather["wind_gusts_10m"][w],
        }

    start_key = f"{day_s}T{scoring.DAY_START:02d}:00"
    rain_72h = _sum_before(runoff["precipitation"], runoff["time"], start_key, 72)

    # Peak surge index over the 72 h before the diving day: visibility lags swell.
    start = mi[start_key]
    hist = []
    for k in range(max(0, start - 72), start):
        eff = scoring.effective_swell(marine["swell_wave_height"][k], marine["swell_wave_direction"][k], site)
        s = scoring.surge_index(eff, marine["swell_wave_period"][k], site.get("shallow", False))
        if s is not None:
            hist.append(s)
    max_surge_72h = max(hist) if hist else None

    hist_pen = scoring.history_penalty(max_surge_72h)
    rain_pen = scoring.rain_penalty(rain_72h, site["runoff"]["sensitivity"])
    hours = [hour_row(h) for h in range(scoring.DAY_START, scoring.DAY_END)]
    scored = scoring.hourly_scores(site, hours, hist_pen + rain_pen)
    visibility = scoring.visibility_outlook(hist_pen, rain_pen)
    windows = [rate_window(site, scored[a - scoring.DAY_START : b - scoring.DAY_START], a, b, visibility,
                           hist_pen, rain_pen, rain_72h, max_surge_72h) for a, b in scoring.WINDOWS]
    best = max(windows, key=lambda w: w["score"])  # the earlier window wins a tie

    day_keys = [k for k in marine["time"] if k.startswith(day_s)]
    levels = [marine["sea_level_height_msl"][mi[k]] for k in day_keys]
    temps = [t for t in (marine["sea_surface_temperature"][mi[k]] for k in day_keys) if t is not None]

    u = sum(math.sin(math.radians(x["wind_from_deg"])) * x["wind_kn"] for x in hours if x["wind_from_deg"] is not None)
    v = sum(math.cos(math.radians(x["wind_from_deg"])) * x["wind_kn"] for x in hours if x["wind_from_deg"] is not None)
    day = {
        "max_gust_kn": max((x["gust_kn"] for x in hours if x["gust_kn"] is not None), default=None),
        "mean_wind_kn": round(sum(x["wind_kn"] or 0 for x in hours) / len(hours), 1),
        "wind_from_deg": round(math.degrees(math.atan2(u, v)) % 360),
        "max_swell_m": max((x["swell_m"] for x in hours if x["swell_m"] is not None), default=None),
        "swell_from_deg": hours[len(hours) // 2]["swell_from_deg"],
    }
    return {
        "date": day_s,
        "score": best["score"],
        "rating": best["rating"],
        "best_window": {"start": best["start"], "end": best["end"]},
        "visibility": visibility,
        "windows": windows,
        "metrics": {
            "rain_72h_mm": rain_72h,
            "max_surge_72h": round(max_surge_72h, 2) if max_surge_72h is not None else None,
            "sea_temp_c": round(sum(temps) / len(temps), 1) if temps else None,
        },
        "day": day,
        "penalties": {
            "swell_history": round(hist_pen, 1),
            "rain_runoff": round(rain_pen, 1),
        },
        "tides": [t for t in scoring.tide_turns(day_keys, levels) if "06:00" <= t["time"] <= "20:00"],
        "hourly": [{"time": x["time"], "score": round(x["score"])} for x in scored],
    }


def summarise(days, site_results, sites):
    """Data-driven summary: which day is better, and the best bets."""
    by_id = {s["id"]: s for s in sites}
    per_day = []
    for i, d in enumerate(days):
        rows = sorted(((r["days"][i], r["id"]) for r in site_results), key=lambda x: -x[0]["score"])
        mean = sum(x[0]["score"] for x in rows) / len(rows)
        good = sum(1 for x in rows if x[0]["rating"] == "Good")
        top = rows[0]
        per_day.append({
            "date": d.isoformat(),
            "day": d.strftime("%A"),
            "mean_score": round(mean),
            "good_sites": good,
            "best_site": top[1],
            "best_site_name": by_id[top[1]]["name"],
            "best_rating": top[0]["rating"],
            "best_window": top[0]["best_window"],
        })
    for i, p in enumerate(per_day):
        days_i = [r["days"][i]["day"] for r in site_results]
        south = next((r["days"][i]["day"] for r in site_results if by_id[r["id"]]["area"] == "South coast"), days_i[0])
        u = sum(math.sin(math.radians(x["wind_from_deg"])) * x["mean_wind_kn"] for x in days_i)
        v = sum(math.cos(math.radians(x["wind_from_deg"])) * x["mean_wind_kn"] for x in days_i)
        p["conditions"] = {
            "wind_from": scoring.compass(math.degrees(math.atan2(u, v)) % 360),
            "mean_wind_kn": round(sum(x["mean_wind_kn"] for x in days_i) / len(days_i)),
            "max_gust_kn": round(max(x["max_gust_kn"] or 0 for x in days_i)),
            "south_swell_m": south["max_swell_m"],
            "south_swell_from": scoring.compass(south["swell_from_deg"]),
        }
    a, b = per_day
    if abs(a["mean_score"] - b["mean_score"]) < 8:
        headline = "Both days look similar"
    else:
        better = a if a["mean_score"] > b["mean_score"] else b
        headline = f"{better['day']} is the better day"
    parts = []
    for p in per_day:
        c = p["conditions"]
        parts.append(f"{p['day']}: {c['wind_from']} wind around {c['mean_wind_kn']} kn, gusts to {c['max_gust_kn']} kn; "
                     f"{c['south_swell_from']} swell up to {c['south_swell_m']:.1f} m in Cook Strait. "
                     f"{p['good_sites']} of {len(site_results)} sites rated Good; best bet {p['best_site_name']} "
                     f"({p['best_rating']}, {p['best_window']['start']}–{p['best_window']['end']}).")
    return {"headline": headline, "text": " ".join(parts), "days": per_day}


def water_quality(sites, issued_at, fetch=lawa.fetch):
    """LAWA status per site at issue time, fetched once per LAWA site. Informational: never scored."""
    cache, out = {}, {}
    for site in sites:
        cfg = site.get("lawa")
        if not cfg:
            continue
        if cfg["path"] not in cache:
            cache[cfg["path"]] = {**fetch(cfg), "checked_at": issued_at}
        out[site["id"]] = {**cache[cfg["path"]], "distance_km": cfg.get("distance_km")}
    return out


def build(sites, issue_date, issued_at, fc, fetch_lawa=lawa.fetch):
    sat, sun = next_weekend(issue_date)
    wq = water_quality(sites, issued_at, fetch_lawa)
    results = []
    for site in sites:
        results.append({"id": site["id"], "water_quality": wq.get(site["id"]),
                        "days": [site_day(site, d, fc) for d in (sat, sun)]})
        log.info("scored %s: %s", site["id"], ", ".join(
            f"{d['date']} {w['start']}–{w['end']} {w['score']} {w['rating']}"
            for d in results[-1]["days"] for w in d["windows"]))
    return {
        "id": sat.isoformat(),
        "issued_at": issued_at,
        "weekend": [sat.isoformat(), sun.isoformat()],
        "rules_version": scoring.RULES_VERSION,
        "summary": summarise((sat, sun), results, sites),
        "sites": results,
    }


def append_report(existing, report, sites_doc):
    """Append, replacing any report for the same weekend. Keeps history in weekend order."""
    doc = existing or {}
    reports = [r for r in doc.get("reports", []) if r["id"] != report["id"]]
    replaced = len(reports) != len(doc.get("reports", []))
    reports.append(report)
    reports.sort(key=lambda r: r["id"])
    return {
        "schema_version": SCHEMA_VERSION,
        "title": "The Wellington Dive Site Conditions Report",
        "sources": SOURCES,
        "sites": sites_doc["sites"],
        "sites_note": sites_doc["note"],
        "reports": reports,
    }, replaced


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sites", default=os.path.join(root, "sites.json"))
    ap.add_argument("--out", default=os.path.join(root, "site", "data", "reports.json"))
    ap.add_argument("--date", help="issue date, YYYY-MM-DD (NZ); default today")
    ap.add_argument("--dry-run", action="store_true", help="print the report instead of writing it")
    args = ap.parse_args(argv)

    now = dt.datetime.now(NZ)
    issue_date = dt.date.fromisoformat(args.date) if args.date else now.date()
    with open(args.sites, encoding="utf-8") as f:
        sites_doc = json.load(f)

    started = time.monotonic()
    report = build(sites_doc["sites"], issue_date, now.isoformat(timespec="seconds"), Forecasts())
    log.info("built report for weekend %s in %.1fs: %s", report["id"], time.monotonic() - started,
             report["summary"]["headline"])
    if args.dry_run:
        json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
        return 0

    existing = None
    if os.path.exists(args.out):
        with open(args.out, encoding="utf-8") as f:
            existing = json.load(f)
    doc, replaced = append_report(existing, report, sites_doc)
    tmp = args.out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, args.out)
    log.info("%s weekend %s in %s (%d reports)", "replaced" if replaced else "appended", report["id"],
             args.out, len(doc["reports"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
