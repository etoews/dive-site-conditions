"""Build the report's land polygons from an OpenStreetMap coastline extract.

Input: Overpass JSON of `way["natural"="coastline"]` with `out geom` for BBOX.
Output: JSON of land polygons (lon/lat rings, simplified) clipped to BBOX.

OSM coastline ways have land on the left. Open chains are clipped to the
bounding box and closed by walking the box edge anticlockwise, which keeps
land on the left.

Usage: python3 tools/build_map.py <overpass.json> <out.json>
"""

import json
import logging
import math
import sys

log = logging.getLogger("build_map")

BBOX = (174.66, -41.40, 174.92, -41.06)  # west, south, east, north
TOLERANCE_M = 12.0
LAT0 = math.radians(-41.23)


def _key(p):
    return (round(p[0], 7), round(p[1], 7))


def stitch(ways):
    """Join ways sharing end points into chains (lists of (lon, lat))."""
    chains = [list(w) for w in ways if len(w) >= 2]
    merged = True
    while merged:
        merged = False
        starts = {}
        for i, c in enumerate(chains):
            starts.setdefault(_key(c[0]), i)
        for i, c in enumerate(chains):
            if c is None or _key(c[0]) == _key(c[-1]):
                continue
            j = starts.get(_key(c[-1]))
            if j is not None and j != i and chains[j] is not None:
                chains[i] = c + chains[j][1:]
                chains[j] = None
                merged = True
                break
        chains = [c for c in chains if c is not None]
    return chains


def inside(p, box=BBOX):
    return box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]


def clip_segment(a, b, box=BBOX):
    """Liang–Barsky: return (t0, t1) of segment a→b inside the box, or None."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - box[0]), (dx, box[2] - a[0]), (-dy, a[1] - box[1]), (dy, box[3] - a[1])):
        if p == 0:
            if q < 0:
                return None
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
    if t0 > t1:
        return None
    return t0, t1


def lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def clip_chain(chain, box=BBOX):
    """Split a chain into pieces inside the box, each entering and leaving at the edge."""
    pieces, cur = [], None
    for a, b in zip(chain, chain[1:]):
        r = clip_segment(a, b, box)
        if r is None:
            continue
        t0, t1 = r
        p0, p1 = lerp(a, b, t0), lerp(a, b, t1)
        if cur is None:
            cur = [p0]
        cur.append(p1)
        if t1 < 1.0:
            pieces.append(cur)
            cur = None
    if cur is not None:
        pieces.append(cur)
    return pieces


def perimeter_t(p, box=BBOX):
    """Position on the box edge, anticlockwise from the south-west corner, in [0, 4)."""
    w, s, e, n = box
    eps = 1e-9
    if abs(p[1] - s) < eps:
        return (p[0] - w) / (e - w)
    if abs(p[0] - e) < eps:
        return 1 + (p[1] - s) / (n - s)
    if abs(p[1] - n) < eps:
        return 2 + (e - p[0]) / (e - w)
    return 3 + (n - p[1]) / (n - s)


def corners_between(t_from, t_to, box=BBOX):
    """Box corners passed walking anticlockwise from t_from to t_to."""
    w, s, e, n = box
    corner = {1: (e, s), 2: (e, n), 3: (w, n), 4: (w, s)}
    if t_to <= t_from:
        t_to += 4
    out = []
    k = math.floor(t_from) + 1
    while k < t_to:
        out.append(corner[(k - 1) % 4 + 1])
        k += 1
    return out


def assemble(pieces, box=BBOX):
    """Close edge-to-edge pieces into land rings by walking the box anticlockwise."""
    open_pieces = [p for p in pieces if len(p) >= 2]
    entries = sorted(range(len(open_pieces)), key=lambda i: perimeter_t(open_pieces[i][0], box))
    used, rings = set(), []
    for start in entries:
        if start in used:
            continue
        ring, i = [], start
        while i not in used:
            used.add(i)
            piece = open_pieces[i]
            ring.extend(piece)
            t_exit = perimeter_t(piece[-1], box)
            nxt = min(
                entries,
                key=lambda j: (perimeter_t(open_pieces[j][0], box) - t_exit) % 4,
            )
            ring.extend(corners_between(t_exit, perimeter_t(open_pieces[nxt][0], box), box))
            i = nxt
        rings.append(ring)
    return rings


def project(p):
    return (p[0] * 111320 * math.cos(LAT0), p[1] * 110540)


def simplify(points, tol=TOLERANCE_M):
    """Douglas–Peucker in metres."""
    if len(points) < 3:
        return points
    xy = [project(p) for p in points]
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        (x1, y1), (x2, y2) = xy[i], xy[j]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy) or 1e-9
        best, idx = 0.0, None
        for k in range(i + 1, j):
            d = abs(dy * (xy[k][0] - x1) - dx * (xy[k][1] - y1)) / norm
            if d > best:
                best, idx = d, k
        if idx is not None and best > tol:
            keep[idx] = True
            stack += [(i, idx), (idx, j)]
    return [p for p, k in zip(points, keep) if k]


def build(overpass):
    ways = [[(n["lon"], n["lat"]) for n in e["geometry"]] for e in overpass["elements"] if e.get("geometry")]
    chains = stitch(ways)
    log.info("stitched %d ways into %d chains", len(ways), len(chains))
    rings, pieces = [], []
    for c in chains:
        closed = _key(c[0]) == _key(c[-1])
        if closed and all(inside(p) for p in c):
            rings.append(c)
            continue
        if closed:
            k = next((i for i, p in enumerate(c) if not inside(p)), None)
            if k is None:
                continue
            c = c[k:] + c[1 : k + 1]
        elif inside(c[0]) or inside(c[-1]):
            log.warning("skipping open chain ending inside the box (%d points)", len(c))
            continue
        pieces.extend(clip_chain(c))
    rings.extend(assemble(pieces))
    out = []
    for r in rings:
        mid = len(r) // 2  # split so a closed ring's equal end points don't defeat Douglas–Peucker
        s = simplify(r[: mid + 1])[:-1] + simplify(r[mid:])
        if len(s) >= 4:
            out.append([[round(x, 5), round(y, 5)] for x, y in s])
    log.info("built %d land rings, %d points", len(out), sum(len(r) for r in out))
    return {
        "bbox": list(BBOX),
        "attribution": "Coastline © OpenStreetMap contributors (ODbL)",
        "attribution_url": "https://www.openstreetmap.org/copyright",
        "land": out,
    }


def main(argv):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    with open(argv[1]) as f:
        result = build(json.load(f))
    with open(argv[2], "w") as f:
        json.dump(result, f, separators=(",", ":"))


if __name__ == "__main__":
    main(sys.argv)
