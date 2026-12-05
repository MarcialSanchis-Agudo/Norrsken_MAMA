"""Map helpers for the EasyPlotter site-map block (prototype, validated in chat before porting).

Two functions become nodes later:
  project(lon, lat, lon0, lat0)  -> x_km, y_km   spherical transverse Mercator about (lon0, lat0)
  basemap(path, bbox, tol_deg)   -> lon, lat     coastlines and borders as one NaN-separated polyline

Basemap source: world-atlas 2.0.2 (npm), built from Natural Earth (public domain). Each topology arc is
drawn once, so a border shared by two countries is not drawn twice.
"""
import json
import math

import numpy as np

R_KM = 6371.0088  # mean Earth radius


def project(lon, lat, lon0, lat0):
    """Spherical transverse Mercator, true scale along the central meridian lon0, y = 0 at lat0.
    Distances near the centre are true to within (x / R)^2 / 2: 0.4 % at 600 km, 1.5 % at 1,100 km."""
    lam = np.radians(np.asarray(lon, float) - lon0)
    phi = np.radians(np.asarray(lat, float))
    b = np.cos(phi) * np.sin(lam)
    x = 0.5 * R_KM * np.log((1 + b) / (1 - b))
    y = R_KM * (np.arctan2(np.tan(phi), np.cos(lam)) - math.radians(lat0))
    return x, y


def unproject(x, y, lon0, lat0):
    D = np.asarray(y, float) / R_KM + math.radians(lat0)
    xk = np.asarray(x, float) / R_KM
    lat = np.degrees(np.arcsin(np.sin(D) / np.cosh(xk)))
    lon = lon0 + np.degrees(np.arctan2(np.sinh(xk), np.cos(D)))
    return lon, lat


def _arcs(topo):
    sx, sy = topo["transform"]["scale"]
    tx, ty = topo["transform"]["translate"]
    for arc in topo["arcs"]:
        a = np.cumsum(np.asarray(arc, float), axis=0)
        yield a[:, 0] * sx + tx, a[:, 1] * sy + ty


def _simplify(lon, lat, tol):
    """Douglas-Peucker in degrees; keeps both ends."""
    n = len(lon)
    if n < 3 or tol <= 0:
        return lon, lat
    keep = np.zeros(n, bool); keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        dx, dy = lon[j] - lon[i], lat[j] - lat[i]
        seg = math.hypot(dx, dy)
        px, py = lon[i + 1:j] - lon[i], lat[i + 1:j] - lat[i]
        d = np.abs(dx * py - dy * px) / seg if seg > 0 else np.hypot(px, py)
        k = int(np.argmax(d))
        if d[k] > tol:
            m = i + 1 + k; keep[m] = True
            stack += [(i, m), (m, j)]
    return lon[keep], lat[keep]


def basemap(path, bbox, tol_deg=0.0):
    """bbox = (lon_min, lat_min, lon_max, lat_max). Returns NaN-separated lon, lat arrays of every arc piece
    that falls inside the box (pieces leaving the box are cut there)."""
    topo = json.load(open(path))
    x0, y0, x1, y1 = bbox
    out_x, out_y = [], []
    for lon, lat in _arcs(topo):
        inside = (lon >= x0) & (lon <= x1) & (lat >= y0) & (lat <= y1)
        if not inside.any():
            continue
        edges = np.flatnonzero(np.diff(np.r_[0, inside.astype(int), 0]))
        for s, e in zip(edges[::2], edges[1::2]):
            if e - s < 2:
                continue
            a, b = _simplify(lon[s:e], lat[s:e], tol_deg)
            out_x += [a, [np.nan]]; out_y += [b, [np.nan]]
    if not out_x:
        return np.array([]), np.array([])
    return np.concatenate(out_x)[:-1], np.concatenate(out_y)[:-1]


if __name__ == "__main__":
    import sys
    import pyproj
    rng = np.random.default_rng(0)
    worst = 0.0
    for lon0, lat0 in ((15.0, 62.0), (10.0, 52.0)):
        lon = lon0 + rng.uniform(-20, 20, 5000); lat = rng.uniform(35, 71, 5000)
        x, y = project(lon, lat, lon0, lat0)
        tm = pyproj.Proj(proj="tmerc", lon_0=lon0, lat_0=lat0, R=R_KM * 1000, k_0=1)
        X, Y = tm(lon, lat)
        worst = max(worst, np.max(np.hypot(x - X / 1000, y - Y / 1000)))
        lo, la = unproject(x, y, lon0, lat0)
        assert np.max(np.abs(lo - lon)) < 1e-9 and np.max(np.abs(la - lat)) < 1e-9
    assert worst < 1e-6, worst
    # distance check: Stockholm (59.329, 18.069) to Kiruna (67.856, 20.225), great circle 958.5 km by haversine
    def hav(a, b):
        p1, p2 = np.radians(a[0]), np.radians(b[0]); dl = np.radians(b[1] - a[1])
        h = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
        return 2 * R_KM * np.arcsin(np.sqrt(h))
    st, ki = (59.329, 18.069), (67.856, 20.225)
    xs, ys = project([st[1], ki[1]], [st[0], ki[0]], 15.0, 62.0)
    dmap, dgc = math.hypot(xs[1] - xs[0], ys[1] - ys[0]), hav(st, ki)
    assert abs(dmap / dgc - 1) < 0.005, (dmap, dgc)
    # basemap: NaN separation, everything inside the box, simplification only removes points
    lo, la = basemap(sys.argv[1], (10, 55, 25, 70), 0.0)
    lo2, la2 = basemap(sys.argv[1], (10, 55, 25, 70), 0.02)
    ok = ~np.isnan(lo)
    assert ok.sum() > 1000 and (lo[ok] >= 10).all() and (la[ok] <= 70).all() and np.isnan(lo).sum() == np.isnan(la).sum()
    assert (~np.isnan(lo2)).sum() < ok.sum()
    print(f"ok: projection vs pyproj max {worst:.1e} km; round trip < 1e-9 deg; "
          f"Stockholm-Kiruna map {dmap:.1f} km vs great circle {dgc:.1f} km ({100*(dmap/dgc-1):+.2f} %); "
          f"Sweden basemap {ok.sum()} pts, simplified {(~np.isnan(lo2)).sum()}")
