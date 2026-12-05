#!/usr/bin/env python3
"""Block 1, geometry: river width along the first 1 km below an outlet, from OpenStreetMap water polygons.

  pip install osmnx geopandas shapely pyproj matplotlib
  python reach_from_osm.py --selftest                       # offline geometry checks
  python reach_from_osm.py --site H326                      # outlet = point in sites/H326/site.json
  python reach_from_osm.py --site H326 --outlet 63.2655 17.2101   # outlet you located on the map
  python reach_from_osm.py --site H326 --reverse            # if the plot shows the path going upstream

Writes sites/<id>/reach.csv (contract: s_m,width_m,width_sd_m,source + lat,lon), reach_check.png and
reach_meta.json (dams, weirs and bridges met along the path). Widths are ESTIMATES from mapped polygons:
kind = model. Look at reach_check.png before trusting any row.

Method: take the mapped river centreline nearest the outlet, walk downstream along it (OSM draws
waterways in flow direction; that is a convention, so check the plot), and at each station cut the water
polygon with a line perpendicular to the centreline. Width = length of the cut that contains the
centreline. width_sd = spread of the width within +-40 m along the river, combined with a 5 m mapping floor.
"""
import argparse, json, math, pathlib, sys, datetime
from shapely.geometry import LineString, Point, MultiLineString
from shapely.ops import unary_union, substring

STATIONS = (0, 200, 400, 600, 800, 1000)
MAP_FLOOR_M = 5.0      # assumption: mapping accuracy of a bank line
HALF_TRANSECT_M = 3000.0


def downstream_path(lines, p, length, reverse=False):
    """lines: list of LineStrings drawn in flow direction (metres). Returns the path of `length` metres that
    starts at the point of the nearest line closest to p and follows connected lines downstream."""
    if reverse:
        lines = [LineString(list(l.coords)[::-1]) for l in lines]
    i = min(range(len(lines)), key=lambda k: lines[k].distance(p))
    ln = lines[i]
    first = substring(ln, ln.project(p), ln.length)
    path = list(first.coords) if first.geom_type == "LineString" else [first.coords[0]]
    total, used = (first.length if first.geom_type == "LineString" else 0.0), {i}
    while total < length:
        end = Point(path[-1])
        cands = [j for j, l in enumerate(lines) if j not in used and Point(l.coords[0]).distance(end) < 1.0]
        if not cands:
            break
        j = max(cands, key=lambda k: lines[k].length)
        path += list(lines[j].coords)[1:]; total += lines[j].length; used.add(j)
    full = LineString(path) if len(path) > 1 else None
    return (substring(full, 0, min(length, full.length)) if full else None), lines[i].distance(p)


def width_at(path, s, water):
    """Width of the water polygon across the path at distance s. Returns (width, point) or (nan, point)."""
    p = path.interpolate(s)
    a, b = path.interpolate(max(s - 5, 0)), path.interpolate(min(s + 5, path.length))
    tx, ty = b.x - a.x, b.y - a.y
    nrm = math.hypot(tx, ty)
    if nrm == 0:
        return float("nan"), p
    nx, ny = -ty / nrm, tx / nrm
    cut = LineString([(p.x - HALF_TRANSECT_M * nx, p.y - HALF_TRANSECT_M * ny),
                      (p.x + HALF_TRANSECT_M * nx, p.y + HALF_TRANSECT_M * ny)]).intersection(water)
    parts = list(cut.geoms) if hasattr(cut, "geoms") else [cut]
    parts = [g for g in parts if g.geom_type == "LineString" and g.length > 0]
    if not parts:
        return float("nan"), p
    g = min(parts, key=lambda q: q.distance(p))
    return (g.length if g.distance(p) < 30.0 else float("nan")), p   # centreline must lie in or beside the water


def reach_table(path, water, stations=STATIONS):
    rows = []
    for s in stations:
        if s > path.length + 1e-6:
            break
        w, p = width_at(path, s, water)
        near = [width_at(path, min(max(s + d, 0), path.length), water)[0] for d in (-40, -20, 0, 20, 40)]
        near = [v for v in near if v == v]
        sd_along = (sum((v - sum(near) / len(near)) ** 2 for v in near) / len(near)) ** 0.5 if len(near) > 1 else 0.0
        rows.append({"s_m": s, "width_m": w, "width_sd_m": math.hypot(sd_along, MAP_FLOOR_M), "x": p.x, "y": p.y})
    return rows


def selftest():
    # 1. straight channel of known width 80 m, two connected centreline pieces
    l1, l2 = LineString([(0, 0), (600, 0)]), LineString([(600, 0), (1500, 0)])
    water = LineString([(-100, 0), (1600, 0)]).buffer(40, cap_style=2)
    path, d = downstream_path([l2, l1], Point(100, 10), 1000)
    assert abs(path.length - 1000) < 1e-9 and abs(d - 10) < 1e-9 and abs(path.coords[0][0] - 100) < 1e-9
    rows = reach_table(path, water)
    assert len(rows) == 6 and all(abs(r["width_m"] - 80) < 1e-6 for r in rows), rows
    assert all(abs(r["width_sd_m"] - MAP_FLOOR_M) < 1e-6 for r in rows)
    # 2. reversed drawing direction is recovered with reverse=True
    rev = [LineString([(1500, 0), (600, 0)]), LineString([(600, 0), (0, 0)])]
    path_r, _ = downstream_path(rev, Point(100, 10), 1000, reverse=True)
    assert abs(path_r.coords[0][0] - 100) < 1e-9 and abs(path_r.coords[-1][0] - 1100) < 1e-9
    # 3. curved channel (arc of radius 2000 m), constant half-width 30 m: width 60 m along the bend
    arc = LineString([(2000 * math.sin(t / 2000), 2000 * (1 - math.cos(t / 2000))) for t in range(0, 1501, 5)])
    w = [r["width_m"] for r in reach_table(substring(arc, 100, 1100), arc.buffer(30, cap_style=2))]
    assert max(abs(v - 60) for v in w) < 0.05, w
    # 4. width that grows linearly 60 -> 160 m over 1 km: recovered at each station, sd above the floor
    import shapely.geometry as sg
    wedge = sg.Polygon([(0, -30), (1000, -80), (1000, 80), (0, 30)])
    rows = reach_table(LineString([(0, 0), (1000, 0)]), wedge)
    assert all(abs(r["width_m"] - (60 + 0.1 * r["s_m"])) < 1e-6 for r in rows), rows
    assert rows[2]["width_sd_m"] > MAP_FLOOR_M
    # 5. an island splits the transect: only the branch holding the centreline counts
    island = sg.Polygon([(300, 10), (700, 10), (700, 25), (300, 25)])
    rows = reach_table(LineString([(0, 0), (1000, 0)]), water.difference(island), stations=(400,))
    assert abs(rows[0]["width_m"] - 50) < 1e-6, rows
    print("selftest ok: straight 80 m, bend 60 m (max error %.3f m), wedge, island" % max(abs(v - 60) for v in w))


def fetch(lat, lon, dist):
    import osmnx as ox
    g = ox.features_from_point((lat, lon), {"natural": "water", "waterway": True}, dist=dist).to_crs(3006)
    kind = g.geometry.geom_type
    ww = g["waterway"] if "waterway" in g else None
    rivers = g[kind.isin(["LineString"]) & ww.isin(["river", "canal"])] if ww is not None else g.iloc[0:0]
    polys = g[kind.isin(["Polygon", "MultiPolygon"])]
    obst = g[ww.isin(["dam", "weir", "lock_gate"])] if ww is not None else g.iloc[0:0]
    try:
        br = ox.features_from_point((lat, lon), {"bridge": True}, dist=dist).to_crs(3006)
    except Exception:
        br = None
    return rivers, polys, obst, br


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site"); ap.add_argument("--outlet", nargs=2, type=float, metavar=("LAT", "LON"))
    ap.add_argument("--reverse", action="store_true"); ap.add_argument("--dist", type=float, default=3000)
    ap.add_argument("--root", default="sites"); ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    from pyproj import Transformer
    import pandas as pd
    sd = pathlib.Path(a.root) / a.site
    site = json.loads((sd / "site.json").read_text())
    lat, lon = a.outlet or (site["outlet"]["lat"], site["outlet"]["lon"])
    fwd = Transformer.from_crs(4326, 3006, always_xy=True); inv = Transformer.from_crs(3006, 4326, always_xy=True)
    p = Point(*fwd.transform(lon, lat))
    rivers, polys, obst, br = fetch(lat, lon, a.dist)
    if rivers.empty or polys.empty:
        sys.exit(f"{a.site}: no mapped river line or water polygon within {a.dist:.0f} m of ({lat}, {lon})")
    water = unary_union(list(polys.geometry))
    path, snap = downstream_path(list(rivers.geometry), p, 1000.0, a.reverse)
    if path is None:
        sys.exit(f"{a.site}: could not follow the river from the outlet")
    rows = reach_table(path, water)
    today = datetime.date.today().isoformat()
    src = f"OpenStreetMap water polygon via Overpass, retrieved {today}; estimate, not surveyed"
    for r in rows:
        r["lon"], r["lat"] = inv.transform(r.pop("x"), r.pop("y")); r["source"] = src
    t = pd.DataFrame(rows)[["s_m", "width_m", "width_sd_m", "source", "lat", "lon"]]
    bad = t.width_m.isna().sum()
    t.round({"width_m": 1, "width_sd_m": 1, "lat": 6, "lon": 6}).to_csv(sd / "reach.csv", index=False)

    met = []
    for name, gdf in (("waterway", obst), ("bridge", br)):
        if gdf is None or gdf.empty:
            continue
        for _, f in gdf[gdf.geometry.distance(path) < 30].iterrows():
            met.append({"type": f.get("waterway") if name == "waterway" else "bridge", "name": f.get("name") if isinstance(f.get("name"), str) else None,
                        "s_m": round(path.project(f.geometry.centroid))})
    meta = {"outlet_used": {"lat": lat, "lon": lon, "from": "command line" if a.outlet else "site.json"},
            "snap_distance_m": round(snap, 1), "path_length_m": round(path.length, 1), "reversed": a.reverse,
            "stations_without_width": int(bad), "obstacles_within_30m_of_path": sorted(met, key=lambda m: m["s_m"]),
            "kind": "model", "source": src}
    (sd / "reach_meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))

    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 8))
    polys.plot(ax=ax, color="#9ecae1"); rivers.plot(ax=ax, color="#3182bd", lw=0.8)
    ax.plot(*path.xy, color="k", lw=2); ax.plot(p.x, p.y, "r*", ms=14)
    for r, (_, row) in zip(rows, t.iterrows()):
        q = path.interpolate(row.s_m); ax.annotate(f"{row.s_m:.0f} m: {row.width_m:.0f}", (q.x, q.y), fontsize=8)
    ax.set_xlim(p.x - 1500, p.x + 1500); ax.set_ylim(p.y - 1500, p.y + 1500); ax.set_aspect("equal")
    ax.set_title(f"{a.site}: black = path walked downstream from the red star. Check the direction.")
    fig.savefig(sd / "reach_check.png", dpi=130)
    print(t.drop(columns="source").to_string(index=False)); print(json.dumps(meta, indent=1, ensure_ascii=False))
    if snap > 100:
        print(f"WARNING: outlet is {snap:.0f} m from the nearest mapped river line; pass --outlet with the real tailrace.")


if __name__ == "__main__":
    main()
