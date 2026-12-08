"""Swimming water quality from LAWA (Land, Air, Water Aotearoa), shown for information only.

LAWA publishes no documented API. This reads the public "Can I swim here?" site
page for the current status, and the JSON endpoint that page uses for the
long-term grade. If either changes shape, the report carries "Unavailable"
rather than failing.
"""

import html
import json
import logging
import re
import urllib.request

log = logging.getLogger("lawa")

BASE = "https://www.lawa.org.nz"
USER_AGENT = "wellington-dive-conditions-report/1.0"

_GRADE_DIV = re.compile(r'data-grade-dashboard="(\d+)".*?grade-icon[^"]*?\b(risk-[a-z-]+)"', re.S)
_LABEL = re.compile(r'grade-icon--label"><span>\s*([^<]+?)\s*<a', re.S)
_SAMPLE = re.compile(r'id="sample-date">\s*<p>(.*?)</p>', re.S)
UNAVAILABLE = {"status": "Unavailable", "level": "unknown"}


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def risk_level(css_class):
    """Map LAWA's icon class (e.g. risk-low-weekly) to low / medium / high / unknown."""
    m = re.match(r"risk-(low|medium|high)", css_class or "")
    return m.group(1) if m else "unknown"


def parse_site_page(page):
    """Extract the current status from a LAWA swim site page. Returns None if the markup isn't recognised."""
    grade, label = _GRADE_DIV.search(page), _LABEL.search(page)
    if not grade or not label:
        return None
    basis = _SAMPLE.search(page)
    basis_text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", basis.group(1)))).strip() if basis else None
    return {
        "page_id": grade.group(1),
        "status": html.unescape(label.group(1)),
        "level": risk_level(grade.group(2)),
        "basis": basis_text,
    }


def parse_grade(body):
    """Long-term grade JSON → dict, or None when LAWA has no grade."""
    data = json.loads(body) if body else None
    if not data or data.get("rating") in (None, "", "N/A"):
        return None
    try:
        hazen = round(float(data["hazenResult"]))
    except (KeyError, TypeError, ValueError):
        hazen = None
    return {"grade": data["rating"], "hazen95_enterococci": hazen}


def fetch(site_cfg):
    """Current status and long-term grade for one LAWA site config {name, path, distance_km}."""
    url = BASE + site_cfg["path"]
    out = {"name": site_cfg["name"], "url": url, "distance_km": site_cfg.get("distance_km")}
    try:
        status = parse_site_page(_get(url))
    except Exception as exc:
        log.warning("LAWA page fetch failed for %s: %s", site_cfg["name"], exc)
        status = None
    if status is None:
        log.warning("LAWA status unavailable for %s", site_cfg["name"])
        return {**out, **UNAVAILABLE}
    out.update({k: status[k] for k in ("status", "level", "basis")})
    try:
        out["long_term"] = parse_grade(_get(f"{BASE}/umbraco/api/swimservice/getlongtermgrade?relatedSiteId={status['page_id']}"))
    except Exception as exc:
        log.warning("LAWA long-term grade fetch failed for %s: %s", site_cfg["name"], exc)
        out["long_term"] = None
    log.info("LAWA %s: %s (%s)", site_cfg["name"], out["status"], out["level"])
    return out
