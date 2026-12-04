#!/usr/bin/env python3
"""Stage B, step 7: river widths at s = 0, 200, ..., 1000 m below the outlet -> reach.csv.

Per candidate (all metric work in the site's local UTM zone):
  1. reach = 1 km downstream of the outlet along the OSM river centreline (reach_osm.refine_reach), or
     the coarse HydroRIVERS chain if OSM has none (flagged); outlet = auto/stage_b/<id>/outlet.json once
     step 2 exists, else the snapped plant point,
  2. OSM water polygons around the reach; at each station three transects 25 m apart (04_auto_screen.width_at),
     mean = width, spread = width_sd (floored at 5 %), exactly as 04_auto_screen.widths_along does,
     but the transect may start up to MAX_OFF_M from the water because HydroRIVERS lines are coarse (~15"),
  3. stations OSM cannot measure fall back to the nearest SWORD v17c node within SWORD_MAX_M:
     SWOT-observed width median (width_obs_p50, if n_obs >= MIN_SWOT_OBS; sd = 1.4826 x MAD) or else the
     GRWL width (sd = sqrt(width_var)); sd floored at 10 %. Missing stays null with a flag, never a guess.
Outputs in auto/stage_b/<id>/: reach.csv (s_m,width_m,width_sd_m,source) and widths.json (per station:
OSM and SWORD values side by side, chosen value, UTM zone, reach as lon/lat coordinates, flags).
Usage:
  python stage_b/b_widths.py --selftest
  python stage_b/b_widths.py --ids H326 H716
  python stage_b/b_widths.py --all --countries SE [--no-sword]
"""
import argparse, json, math, pathlib, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "stage_b"))
import pandas as pd  # noqa: E402

import hydro_common as hc  # noqa: E402
import reach_osm as ro  # noqa: E402

STATIONS = [0, 200, 400, 600, 800, 1000]
JITTER_M = 25.0
MAX_OFF_M = 250.0          # 04 uses 150 m; HydroRIVERS lines are often 100-200 m off the water
SWORD_MAX_M = 300.0
MIN_SWOT_OBS = 5
LAKE_WIDTH_M = 800.0       # wider than this: the transect crossed a lake or reservoir basin
OUT = ROOT / "auto" / "stage_b"


# ---------------------------------------------------------------- pure logic (tested offline)

def osm_widths(reach, water, stations=STATIONS, jitter=JITTER_M, max_off=MAX_OFF_M):
    """Same as 04_auto_screen.widths_along, with max_off exposed. -> [(s, width or None, sd or None)]."""
    rows = []
    for s in stations:
        vals = []
        for ds in (-jitter, 0.0, jitter):
            t = min(max(s + ds, 0.0), reach.length)
            p = reach.interpolate(t)
            a = reach.interpolate(min(t + 5, reach.length)); b = reach.interpolate(max(t - 5, 0))
            w = hc.width_at(water, p, math.atan2(a.y - b.y, a.x - b.x), max_off=max_off) if water is not None else None
            if w is not None:
                vals.append(w)
        if vals:
            m = sum(vals) / len(vals)
            sd = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5
            rows.append((s, round(m, 1), round(max(sd, 0.05 * m), 1)))
        else:
            rows.append((s, None, None))
    return rows


def sword_width(nodes_utm, pt, max_d=SWORD_MAX_M):
    """Nearest SWORD node within max_d of pt -> dict(width, sd, source, lakeflag, dist) or None."""
    if nodes_utm is None or nodes_utm.empty:
        return None
    d = nodes_utm.distance(pt)
    if d.min() > max_d:
        return None
    n = nodes_utm.loc[d.idxmin()]
    swot = n.n_obs >= MIN_SWOT_OBS and pd.notna(n.width_obs_p50) and n.width_obs_p50 > 0
    if swot:
        w = float(n.width_obs_p50)
        sd = 1.4826 * float(n.width_obs_mad) if pd.notna(n.width_obs_mad) else 0.0
        src = f"SWORD v17c node {int(n.node_id)}: SWOT width median, {int(n.n_obs)} obs"
    elif pd.notna(n.width) and n.width > 0:
        w = float(n.width)
        sd = math.sqrt(n.width_var) if pd.notna(n.width_var) and n.width_var > 0 else 0.0
        src = f"SWORD v17c node {int(n.node_id)}: GRWL width (Landsat, near mean discharge)"
    else:
        return None
    return {"width": round(w, 1), "sd": round(max(sd, 0.10 * w), 1), "source": src,
            "lakeflag": None if pd.isna(n.lakeflag) else int(n.lakeflag), "dist_m": round(float(d.min()))}


def choose(stations, osm_rows, sword_rows, osm_src):
    """Combine per station: OSM first, SWORD second. -> (reach DataFrame, per-station detail, flags)."""
    out, detail, flags = [], [], []
    for (s, w, sd), (pt, sw) in zip(osm_rows, sword_rows):
        if w is not None:
            out.append((s, w, sd, osm_src)); used = "osm"
        elif sw is not None:
            out.append((s, sw["width"], sw["sd"], f"{hc.AUTO_TAG} {sw['source']}, {sw['dist_m']} m from station")); used = "sword"
        else:
            out.append((s, None, None, None)); used = None
        detail.append({"s_m": s, "osm_width_m": w, "osm_sd_m": sd, "sword": sw, "used": used})
    df = pd.DataFrame(out, columns=["s_m", "width_m", "width_sd_m", "source"])
    n_ok = int(df.width_m.notna().sum())
    if n_ok < len(df):
        flags.append(f"{len(df) - n_ok} of {len(df)} stations without a width")
    if (df.width_m > LAKE_WIDTH_M).any():
        flags.append(f"width > {LAKE_WIDTH_M:.0f} m at s = {list(df.s_m[df.width_m > LAKE_WIDTH_M])}: transect crossed a lake or reservoir basin")
    if any(d["sword"] and d["sword"]["lakeflag"] == 1 for d in detail):
        flags.append("SWORD marks part of the reach as lake")
    both = [(d["osm_width_m"], d["sword"]["width"]) for d in detail if d["osm_width_m"] and d["sword"]]
    if both:
        r = sorted(o / s for o, s in both)[len(both) // 2]
        if not 0.5 <= r <= 2.0:
            flags.append(f"OSM and SWORD widths disagree (median ratio {r:.2f})")
    return df, detail, flags


# ---------------------------------------------------------------- per site

def run_site(row, by_id, sword_ll, session, today):
    import geopandas as gpd
    geo = ro.site_geometry(row, by_id)
    crs = geo["crs"]
    water, lines = ro.osm_water_and_lines(ro.bbox_lonlat(geo["reach"], crs), session)
    geo = ro.refine_reach(geo, lines)
    reach = geo["reach"]
    flags = list(geo["reach_flags"])
    if not geo["outlet_verified"]:
        flags.append("outlet not verified (snapped plant point): reach may start at the dam, not the tailrace")
    if reach.length < 950:
        flags.append(f"river line only {reach.length:.0f} m below the outlet (sea or lake)")
    stations = [s for s in STATIONS if s <= reach.length + 1]
    wu = None if water is None else water.to_crs(crs).union_all()
    if wu is None:
        flags.append("no OSM water polygons around the reach")
    beyond = [s for s in STATIONS if s not in stations]       # river ends: keep six rows, nulls beyond
    osm_rows = osm_widths(reach, wu, stations) + [(s, None, None) for s in beyond]
    nodes = None
    if sword_ll is not None and len(sword_ll):
        box = ro.to_lonlat_geom(reach.buffer(SWORD_MAX_M + 200), crs)
        nodes = sword_ll[sword_ll.intersects(box)].to_crs(crs)
    pts = [reach.interpolate(min(s, reach.length)) for s in stations]
    sword_rows = [(p, sword_width(nodes, p)) for p in pts] + [(None, None)] * len(beyond)
    osm_src = (f"{hc.AUTO_TAG} OpenStreetMap water polygons via Overpass (queried {today}), 3 transects 25 m apart, "
               f"along {geo['reach_source']}; local UTM EPSG:{crs.to_epsg()}; pool level unknown")
    df, detail, f2 = choose(STATIONS, osm_rows, sword_rows, osm_src)
    flags += f2
    ws = df.width_m.dropna()
    ll = ro.to_lonlat_geom(reach, crs)
    out = {"id": row.id, "utm_epsg": crs.to_epsg(), "outlet_source": geo["outlet_source"],
           "outlet_verified": geo["outlet_verified"], "reach_source": geo["reach_source"], "reach_len_m": round(reach.length),
           "reach_lonlat": [[round(x, 6), round(y, 6)] for x, y in ll.coords],
           "width_median_m": None if ws.empty else round(float(ws.median()), 1),
           "n_osm": sum(d["used"] == "osm" for d in detail), "n_sword": sum(d["used"] == "sword" for d in detail),
           "n_sword_nodes_near": 0 if nodes is None else len(nodes), "stations": detail, "flags": flags}
    d = OUT / row.id; d.mkdir(parents=True, exist_ok=True)
    df.to_csv(d / "reach.csv", index=False)
    (d / "widths.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str))
    return out


# ---------------------------------------------------------------- selftest

def selftest():
    import tempfile
    import geopandas as gpd
    from shapely.geometry import LineString, Point, Polygon
    # 1. straight synthetic channel, 80 m wide, centreline 10 m off the middle: exact, and identical to 04
    reach = LineString([(0, 0), (1000, 0)])
    water = Polygon([(-100, -30), (2000, -30), (2000, 50), (-100, 50)])
    rows = osm_widths(reach, water)
    assert all(abs(w - 80) < 1e-6 for _, w, _ in rows), rows
    assert osm_widths(reach, water, max_off=150) == hc.widths_along(reach, water)
    # 2. coarse centreline 200 m beside the water: 04's 150 m misses it, our 250 m measures it
    far = LineString([(0, 230), (1000, 230)])
    assert all(w is None for _, w, _ in osm_widths(far, water, max_off=150))
    assert all(abs(w - 80) < 1e-6 for _, w, _ in osm_widths(far, water))
    # 3. SWORD fallback: SWOT median preferred, GRWL second, nothing beyond 300 m
    nodes = gpd.GeoDataFrame({"node_id": [1, 2, 3], "reach_id": [1, 1, 1], "width": [90.0, 70.0, 60.0],
                              "width_var": [100.0, 400.0, 100.0], "lakeflag": [0, 0, 0], "n_obs": [12, 0, 12],
                              "width_obs_p50": [85.0, None, 61.0], "width_obs_mad": [4.0, None, 3.0]},
                             geometry=[Point(0, 0), Point(600, 0), Point(5000, 0)])
    a = sword_width(nodes, Point(10, 0)); b = sword_width(nodes, Point(590, 0))
    assert a["width"] == 85.0 and "SWOT" in a["source"] and abs(a["sd"] - 8.5) < 1e-9     # 1.4826*4 = 5.9 < 10 % floor
    assert b["width"] == 70.0 and "GRWL" in b["source"] and b["sd"] == 20.0
    assert sword_width(nodes, Point(2500, 0)) is None
    # 4. choose: OSM first, SWORD second, null + flag when neither; lake width flagged
    osm_rows = [(0, 80.0, 4.0), (200, None, None), (400, None, None), (600, 900.0, 45.0)]
    sw = [(None, None), (None, a), (None, None), (None, None)]
    df, det, fl = choose([0, 200, 400, 600], osm_rows, sw, hc.AUTO_TAG + " osm")
    assert list(df.width_m[:2]) == [80.0, 85.0] and pd.isna(df.width_m[2]) and pd.isna(df.source[2])
    assert df.source[1].startswith(hc.AUTO_TAG) and "SWORD" in df.source[1]
    assert any("without a width" in f for f in fl) and any("lake or reservoir" in f for f in fl)
    assert list(df.columns) == ["s_m", "width_m", "width_sd_m", "source"]
    # 5. end to end on a synthetic river near Forsmo with a 120 m wide water polygon (local UTM)
    import types
    by_id, crs, (x0, y0) = ro.synthetic_by_id()
    lon, lat = gpd.GeoSeries([Point(x0 + 500, y0)], crs=crs).to_crs(4326).iloc[0].coords[0]
    row = types.SimpleNamespace(id="T1", hyriv_id=1, snap_lon=lon, snap_lat=lat)
    g = ro.site_geometry(row, by_id)
    poly = Polygon([(x0 - 1000, y0 - 60), (x0 + 20000, y0 - 60), (x0 + 20000, y0 + 60), (x0 - 1000, y0 + 60)])
    rows = osm_widths(g["reach"], poly)
    assert all(abs(w - 120) < 0.05 for _, w, _ in rows), rows       # exact in UTM (a 3035 reach would be off)
    # 6. hand-made reach.csv in sites/ is recognised (stage C will not overwrite it)
    with tempfile.TemporaryDirectory() as td:
        f = pathlib.Path(td) / "reach.csv"
        df.assign(source=["Lantmäteriet ortofoto 2024"] * 4).to_csv(f, index=False)
        assert hc.reach_is_hand_made(f)
        df.to_csv(f, index=False)
        assert not hc.reach_is_hand_made(f)
    print("b_widths selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ids", nargs="*"); ap.add_argument("--all", action="store_true")
    ap.add_argument("--countries", nargs="*"); ap.add_argument("--no-sword", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.ids and not a.all:
        sys.exit("give --ids ... or --all")
    cand = hc.load_candidates(a.ids)
    if a.countries:
        cand = cand[cand.country.isin([c.upper() for c in a.countries])]
    import requests
    session, today, rows = requests.Session(), time.strftime("%Y-%m-%d"), []
    for cc, grp in cand.groupby("country"):
        by_id = ro.rivers_for(cc).set_index("HYRIV_ID", drop=False)
        sword = None
        if not a.no_sword:
            jrc = hc.load_jrc()
            sword = hc.load_sword_nodes(cc, hc.country_bbox(jrc[jrc.country_code == cc]))
        for i, r in enumerate(grp.itertuples(), 1):
            try:
                o = run_site(r, by_id, sword, session, today)
            except Exception as e:
                print(f"[{cc} {i}/{len(grp)}] {r.id}: FAILED {type(e).__name__}: {str(e)[:200]}", file=sys.stderr); continue
            print(f"[{cc} {i}/{len(grp)}] {r.id} median width {o['width_median_m']} m (OSM {o['n_osm']}, SWORD {o['n_sword']})",
                  file=sys.stderr)
            rows.append({"id": r.id, "name": str(r.name)[:18], "Q_mean_hr": r.Q_mean_hr, "width_median_m": o["width_median_m"],
                         "n_osm": o["n_osm"], "n_sword": o["n_sword"], "flags": "; ".join(o["flags"])[:110]})
    t = pd.DataFrame(rows)
    with pd.option_context("display.width", 250, "display.max_colwidth", 110):
        print(t.to_string(index=False) if len(t) else "no sites done")
    if len(t):
        print(f"\n{len(t)} sites: {int((t.n_osm + t.n_sword == 6).sum())} with all 6 widths, "
              f"{int((t.n_osm + t.n_sword == 0).sum())} with none; SWORD used at {int(t.n_sword.sum())} stations")


if __name__ == "__main__":
    main()
