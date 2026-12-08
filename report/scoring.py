"""Pure scoring rules for dive conditions. No network, no I/O: easy to test and tune.

Inputs are hourly series aligned on the same local times. Thresholds are
initial estimates and are meant to be calibrated against logged dives.
"""

import math

RULES_VERSION = "rules-v1"
DAY_START, DAY_END = 7, 18  # local hours considered for diving (inclusive start, exclusive end)
WINDOW_HOURS = 3

MIN_DRIVER_PENALTY = 3  # smaller effects aren't worth a reader's attention
RATINGS = ((75, "Good"), (55, "Fair"), (35, "Poor"), (-math.inf, "Not recommended"))
COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def compass(deg):
    if deg is None:
        return "—"
    return COMPASS[int(((deg % 360) + 22.5) // 45) % 8]


def angle_diff(a, b):
    """Smallest absolute difference between two bearings, in degrees."""
    return abs((a - b + 180) % 360 - 180)


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def swell_lobe(swell_from, site_swell):
    """Share of open-water swell from `swell_from` that reaches the site (0.1–1)."""
    d = angle_diff(swell_from, site_swell["from_deg"])
    frac = min(d / site_swell["half_width_deg"], 1.0)
    return max(0.1, math.cos(math.radians(frac * 90)))


def effective_swell(height, swell_from, site):
    """Swell height reaching the site, in metres."""
    if height is None or swell_from is None:
        return None
    return height * site["swell"]["exposure"] * swell_lobe(swell_from, site["swell"])


def surge_index(eff_height, period, shallow):
    """Height scaled by period (longer period moves more water at depth); boosted for shallow sites."""
    if eff_height is None:
        return None
    p = clamp(period or 8.0, 4.0, 18.0)
    return eff_height * (p / 10.0) * (1.4 if shallow else 1.0)


def onshore_wind(speed, wind_from, faces_deg):
    """Wind component blowing onto the shore, in knots (0 when offshore)."""
    if speed is None or wind_from is None:
        return None
    return speed * max(0.0, math.cos(math.radians(angle_diff(wind_from, faces_deg))))


def surge_penalty(surge):
    return 0.0 if surge is None else clamp((surge - 0.3) * 50, 0, 70)


def wind_penalty(onshore):
    """Onshore wind builds chop and surf at the entry."""
    return 0.0 if onshore is None else clamp((onshore - 8) * 2.5, 0, 40)


def strength_penalty(speed):
    """Strong wind from any direction: surface chop, and offshore wind blows divers out."""
    return 0.0 if speed is None else clamp((speed - 18) * 2, 0, 40)


def gust_penalty(gust):
    return 0.0 if gust is None else clamp((gust - 30) * 1.5, 0, 40)


def history_penalty(max_surge_72h):
    """Recent big swell stirs sediment; visibility lags by 1–3 days."""
    return 0.0 if max_surge_72h is None else clamp((max_surge_72h - 0.4) * 25, 0, 25)


def rain_penalty(rain_72h_mm, sensitivity):
    """Runoff from recent rain reduces visibility, scaled by how much the site's catchment affects it."""
    return 0.0 if rain_72h_mm is None else clamp((rain_72h_mm * sensitivity - 5) * 1.0, 0, 30)


def rating(score):
    return next(label for floor, label in RATINGS if score >= floor)


POOR_VISIBILITY_CAP = 70  # a day with likely poor visibility is never rated Good


def visibility_outlook(hist_pen, rain_pen):
    total = hist_pen + rain_pen
    if total < 8:
        return "Likely clear"
    if total < 20:
        return "Possibly reduced"
    return "Likely poor"


def hourly_scores(site, hours, day_penalty):
    """Score each hour. `hours` items: dict with swell_m, swell_period_s, swell_from_deg, wind_kn, wind_from_deg, gust_kn."""
    out = []
    for h in hours:
        eff = effective_swell(h["swell_m"], h["swell_from_deg"], site)
        surge = surge_index(eff, h["swell_period_s"], site.get("shallow", False))
        on = onshore_wind(h["wind_kn"], h["wind_from_deg"], site["faces_deg"])
        pens = {
            "surge": surge_penalty(surge),
            "wind": wind_penalty(on),
            "strength": strength_penalty(h["wind_kn"]),
            "gust": gust_penalty(h["gust_kn"]),
        }
        score = clamp(100 - sum(pens.values()) - day_penalty, 0, 100)
        out.append({**h, "eff_swell_m": eff, "surge": surge, "onshore_kn": on, "penalties": pens, "score": score})
    return out


def best_window(scored):
    """Best consecutive WINDOW_HOURS block by mean score. Returns (start_index, mean)."""
    best_i, best_mean = 0, -1.0
    for i in range(0, max(1, len(scored) - WINDOW_HOURS + 1)):
        block = scored[i : i + WINDOW_HOURS]
        m = sum(x["score"] for x in block) / len(block)
        if m > best_mean:
            best_i, best_mean = i, m
    return best_i, best_mean


def drivers(site, window, hist_pen, rain_pen, rain_72h, max_surge_72h):
    """Plain-language reasons, largest effect first."""
    w = window[len(window) // 2]
    items = []
    if w["penalties"]["strength"] > 0:
        items.append((w["penalties"]["strength"], f"Strong {compass(w['wind_from_deg'])} wind {w['wind_kn']:.0f} kn"))
    if w["penalties"]["surge"] > 0:
        items.append((w["penalties"]["surge"],
                      f"{compass(w['swell_from_deg'])} swell {w['swell_m']:.1f} m at {w['swell_period_s']:.0f} s "
                      f"reaches the site as about {w['eff_swell_m']:.1f} m"))
    if w["penalties"]["wind"] > 0:
        items.append((w["penalties"]["wind"], f"Onshore {compass(w['wind_from_deg'])} wind {w['wind_kn']:.0f} kn"))
    if w["penalties"]["gust"] > 0:
        items.append((w["penalties"]["gust"], f"Gusts to {w['gust_kn']:.0f} kn"))
    if hist_pen > 0:
        items.append((hist_pen, "Swell in the past three days may have stirred up sediment"))
    if rain_pen > 0:
        items.append((rain_pen, f"{rain_72h:.0f} mm of rain in the {site['runoff']['label']} over three days"))
    items = sorted((x for x in items if x[0] >= MIN_DRIVER_PENALTY), key=lambda x: -x[0])
    if not items:
        return ["No significant swell, onshore wind or runoff forecast"]
    return [text for _, text in items]


def tide_turns(times, levels):
    """Local highs and lows in an hourly sea-level series (approximate to the hour)."""
    out = []
    for i in range(1, len(levels) - 1):
        a, b, c = levels[i - 1], levels[i], levels[i + 1]
        if None in (a, b, c):
            continue
        if b > a and b >= c:
            out.append({"type": "High", "time": times[i][11:16], "m": round(b, 2)})
        elif b < a and b <= c:
            out.append({"type": "Low", "time": times[i][11:16], "m": round(b, 2)})
    return out
