#!/usr/bin/env python3
"""Stage B, step 5 (downstream-control part): what controls the water level below the plant.

Per candidate, along the HydroRIVERS chain downstream of the outlet, in local UTM (stage_b/reach_osm):
  reservoir  if another hydro plant lies 1 to 15 km downstream along the chain: a JRC plant
             (any size, snapped in stage A, auto/stage_a_all.csv) or an OSM power=plant/generator with
             hydro source within 500 m of the line; or if >= 50 % of the 1 km reach lies inside an OSM
             water=reservoir / landuse=reservoir polygon,
  free       otherwise (flagged when the river reaches the sea or a sink within 15 km, or the reach is
             mostly inside a lake: then the sea or the lake outlet sets the level),
  unknown    if the chain could not be traced.
level_m stays null: the DEM water level comes in task 4; legal dämningsgräns / sänkningsgräns are not
scriptable at scale (05_agent_enrich.py can look them up for the top sites).
Plants within 1 km along the river of the outlet are treated as the same plant complex (twin JRC entries,
or e.g. Hojum and Olidan at Trollhättan) and flagged, not counted as downstream control. OSM
plants within OWN_OSM_M of the JRC point are skipped: that is usually the plant itself (powerhouse).
Writes auto/stage_b/<id>/downstream_control.json (with regulated_low_flow updated for a reservoir).
Usage:
  python stage_b/b_control.py --selftest
  python stage_b/b_control.py --ids H326 H716
  python stage_b/b_control.py --all --countries SE [--no-osm-plants]
"""
import argparse, json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "stage_b"))
import pandas as pd  # noqa: E402

import hydro_common as hc  # noqa: E402
import reach_osm as ro  # noqa: E402

WINDOW_M = 15000
SAME_SITE_UP_M = 300       # ... and upstream of the outlet only this close (twin JRC entries)
SAME_SITE_M = 1000         # a JRC plant closer than this along the river is treated as the same plant complex
OWN_OSM_M = 1000
LINE_TOL_M = 1000          # a JRC plant's snapped point must be this close to the traced line
RES_FRACTION = 0.5
OUT = ROOT / "auto" / "stage_b"


# ---------------------------------------------------------------- pure logic (tested offline)

def plants_downstream(line, s_outlet, plants, own_xy=None, window=WINDOW_M, same=SAME_SITE_M,
                      line_tol=LINE_TOL_M, own_skip=0.0):
    """plants: list of dicts id, name, source, pt (shapely Point, same CRS as line).
    Returns (downstream sorted by distance, same-site twins). Upstream plants are ignored."""
    down, twins = [], []
    for p in plants:
        if line.distance(p["pt"]) > line_tol:
            continue
        if own_xy is not None and own_skip and p["pt"].distance(own_xy) < own_skip:
            continue
        ds = line.project(p["pt"]) - s_outlet
        if -SAME_SITE_UP_M <= ds <= same:
            twins.append(p["id"])
        elif same < ds <= window:
            down.append({"id": p["id"], "name": p["name"], "source": p["source"], "dist_km": round(ds / 1000, 2)})
    return sorted(down, key=lambda d: d["dist_km"]), twins


def same_name(a, b):
    """Loose plant-name match: the first word of the JRC name (>= 4 letters, trailing genitive s dropped)
    appears at the start of a word of the OSM name. 'Boden Boden Hydroelectric ...' ~ 'Bodens Kraftstation'."""
    import re, unicodedata
    def words(x):
        x = unicodedata.normalize("NFKD", str(x or "")).encode("ascii", "ignore").decode().casefold()
        return [w.rstrip("s") for w in re.findall(r"[a-z]+", x)]
    wa, wb = words(a), words(b)
    return bool(wa and len(wa[0]) >= 4 and any(w.startswith(wa[0]) or wa[0].startswith(w) and len(w) >= 4 for w in wb))


def fraction_inside(reach, polys):
    if polys is None or reach.length == 0:
        return 0.0
    return round(reach.intersection(polys).length / reach.length, 3)


def classify_control(next_plants, res_frac, lake_frac, river_ends_km, traced=True):
    """-> (type, basis, flags)."""
    if not traced:
        return "unknown", "HydroRIVERS chain could not be traced downstream", []
    flags, basis = [], []
    if next_plants:
        n = next_plants[0]
        basis.append(f"next hydro plant downstream: {n['name'] or n['id']} ({n['source']}) {n['dist_km']} km along the river")
        flags.append("backwater of the next plant at the outlet not confirmed (needs its dämningsgräns and the DEM level)")
    if res_frac >= RES_FRACTION:
        basis.append(f"{res_frac:.0%} of the 1 km reach inside an OSM reservoir polygon")
    if basis:
        return "reservoir", "; ".join(basis), flags
    if river_ends_km is not None:
        flags.append(f"river reaches the sea or a sink {river_ends_km:.1f} km downstream: that level controls the tailwater")
    if lake_frac >= RES_FRACTION:
        flags.append(f"{lake_frac:.0%} of the reach inside an OSM lake polygon: the lake outlet sets the level")
    return "free", f"no hydro plant within {WINDOW_M / 1000:.0f} km downstream and no reservoir polygon on the reach", flags


# ---------------------------------------------------------------- per site

def jrc_plants_utm(allp, chain_ids, crs, own_id):
    import geopandas as gpd
    sub = allp[allp.hyriv_id.isin(chain_ids) & (allp.id != own_id)]
    if sub.empty:
        return []
    pts = gpd.GeoSeries(gpd.points_from_xy(sub.snap_lon, sub.snap_lat), crs=4326).to_crs(crs)
    return [{"id": r.id, "name": str(r.name)[:40], "source": f"JRC {r.id}, {r.installed_capacity_MW:g} MW", "pt": p}
            for r, p in zip(sub.itertuples(), pts)]


def run_site(row, by_id, allp, session, use_osm=True):
    import geopandas as gpd
    from shapely.geometry import Point
    try:
        geo = ro.site_geometry(row, by_id)
    except Exception as e:
        t, basis, flags = classify_control([], 0, 0, None, traced=False)
        return {"id": row.id, "type": t, "level_m": None, "source": f"{hc.AUTO_TAG} {basis}: {e}", "flags": flags}
    crs, line, s0, reach = geo["crs"], geo["line"], geo["s_outlet"], geo["reach"]
    plants = jrc_plants_utm(allp, geo["chain_ids"], crs, row.id)
    own = gpd.GeoSeries([Point(float(row.lon), float(row.lat))], crs=4326).to_crs(crs).iloc[0]
    down, twins = plants_downstream(line, s0, plants)
    osm_n, mine = 0, []
    if use_osm:
        seg = hc.downstream_piece(line, geo["outlet"], WINDOW_M + 500)
        osm = [{"id": i, "name": n, "source": "OpenStreetMap", "pt": p} for i, n, p in ro.osm_hydro_plants(seg, crs, session)]
        osm_n = len(osm)
        skip = max(OWN_OSM_M, float(getattr(row, "snap_dist_m", 0) or 0) + SAME_SITE_M)
        mine = [o for o in osm if same_name(row.name, o["name"])]
        if mine:
            osm = [o for o in osm if o not in mine]
        d2, _ = plants_downstream(line, s0, osm, own_xy=own, own_skip=skip, line_tol=ro.PLANT_AROUND_M)
        down = sorted(down + d2, key=lambda d: d["dist_km"])
    water, lines = ro.osm_water_and_lines(ro.bbox_lonlat(reach, crs), session)
    reach = ro.refine_reach(geo, lines)["reach"]          # same 1 km reach as b_widths.py
    res = lake = None
    if water is not None:
        w = water.to_crs(crs)
        res = w[w.reservoir].union_all() if w.reservoir.any() else None
        lk = w[~w.reservoir & w.water.isin(["lake", "pond", "basin", None])]
        lake = lk.union_all() if len(lk) else None
    rf, lf = fraction_inside(reach, res), fraction_inside(reach, lake)
    left = geo["line_left_m"]
    ends_km = left / 1000 if geo["river_ends"] and left <= WINDOW_M else None
    t, basis, flags = classify_control(down, rf, lf, ends_km)
    if twins:
        flags.append(f"other JRC entries at the same site (within {SAME_SITE_M} m): {twins}")
    if use_osm and mine:
        flags.append(f"OSM features named like this plant ignored as 'next plant': {[o['name'] for o in mine][:3]}")
    if not geo["outlet_verified"]:
        flags.append("outlet not verified (snapped plant point)")
    reg = hc.regulated_low_flow(getattr(row, "type", None), t)
    out = {"id": row.id, "type": t, "level_m": None,
           "source": f"{hc.AUTO_TAG} {basis} (HydroRIVERS NEXT_DOWN chain, local UTM EPSG:{crs.to_epsg()})",
           "level_note": "DEM water level: task 4. Legal dämningsgräns/sänkningsgräns: not scriptable; 05_agent_enrich.py",
           "next_plants_downstream": down[:5], "reservoir_fraction": rf, "lake_fraction": lf,
           "osm_hydro_features_near_line": osm_n, "regulated_low_flow": reg[0], "regulated_reason": reg[1],
           "outlet_source": geo["outlet_source"], "flags": flags}
    d = OUT / row.id; d.mkdir(parents=True, exist_ok=True)
    (d / "downstream_control.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    return out


# ---------------------------------------------------------------- selftest

def selftest():
    from shapely.geometry import LineString, Point, Polygon
    line = LineString([(0, 0), (20000, 0)])
    pl = [{"id": "UP", "name": "up", "source": "JRC", "pt": Point(200, 0)},          # upstream of outlet at 1000
          {"id": "TWIN", "name": "twin", "source": "JRC", "pt": Point(1150, 30)},    # same site
          {"id": "B", "name": "b", "source": "JRC", "pt": Point(9000, 0)},           # 8 km downstream
          {"id": "C", "name": "c", "source": "JRC", "pt": Point(17000, 0)},          # 16 km: outside window
          {"id": "OFF", "name": "off", "source": "JRC", "pt": Point(5000, 3000)}]    # far from the line
    down, twins = plants_downstream(line, 1000, pl)
    assert [d["id"] for d in down] == ["B"] and down[0]["dist_km"] == 8.0 and twins == ["TWIN"], (down, twins)
    d_o, t_o = plants_downstream(line, 1000, [{"id": "OLIDAN", "name": "o", "source": "JRC", "pt": Point(1630, 0)}])
    assert d_o == [] and t_o == ["OLIDAN"]                                       # 0.63 km: same complex
    # own OSM powerhouse 700 m from the JRC point is skipped, a real one 5 km down is kept
    osm = [{"id": "osm:own", "name": "own", "source": "OSM", "pt": Point(1700, 100)},
           {"id": "osm:far", "name": "far", "source": "OSM", "pt": Point(6000, 50)}]
    d2, _ = plants_downstream(line, 1000, osm, own_xy=Point(1000, 0), own_skip=1000, line_tol=500)
    assert [d["id"] for d in d2] == ["osm:far"]
    # own plant in OSM under a slightly different name is recognised; other plants are not
    assert same_name("Boden Boden Hydroelectric Power Station Sweden", "Bodens Kraftstaton")
    assert same_name("Hojum Hojum Hydroelectric", "Hojums kraftverk") and same_name("Älvkarleby", "Älvkarleby kraftverk")
    assert not same_name("Vittjärv Vittjarv Hydro", "Bodens Kraftstaton") and not same_name("Näs", "Näsby kraftverk")
    assert not same_name("Olidan", None)
    # reservoir polygon covering 600 m of a 1 km reach
    reach = LineString([(1000, 0), (2000, 0)])
    poly = Polygon([(1400, -100), (3000, -100), (3000, 100), (1400, 100)])
    assert fraction_inside(reach, poly) == 0.6 and fraction_inside(reach, None) == 0.0
    t, basis, fl = classify_control(down, 0.0, 0.0, None)
    assert t == "reservoir" and "8.0 km" in basis and any("not confirmed" in f for f in fl)
    assert classify_control([], 0.6, 0.0, None)[0] == "reservoir"
    t, basis, fl = classify_control([], 0.2, 0.7, 4.2)
    assert t == "free" and any("sea" in f for f in fl) and any("lake outlet" in f for f in fl)
    assert classify_control([], 0, 0, None, traced=False)[0] == "unknown"
    # regulated_low_flow follows the control type
    assert hc.regulated_low_flow("HROR", "reservoir")[0] and not hc.regulated_low_flow("HROR", "free")[0]
    # end to end on the synthetic river (no network): JRC plant 8 km downstream -> reservoir
    import types
    import geopandas as gpd
    by_id, crs, (x0, y0) = ro.synthetic_by_id()
    ll = gpd.GeoSeries([Point(x0 + 500, y0), Point(x0 + 8500, y0)], crs=crs).to_crs(4326)
    row = types.SimpleNamespace(id="T1", hyriv_id=1, snap_lon=ll[0].x, snap_lat=ll[0].y, lon=ll[0].x, lat=ll[0].y,
                                type="HROR", snap_dist_m=0)
    geo = ro.site_geometry(row, by_id)
    allp = pd.DataFrame({"id": ["T1", "T2"], "name": ["a", "b"], "installed_capacity_MW": [50.0, 3.0],
                         "hyriv_id": [1, 2], "snap_lon": [ll[0].x, ll[1].x], "snap_lat": [ll[0].y, ll[1].y]})
    pls = jrc_plants_utm(allp, geo["chain_ids"], geo["crs"], "T1")
    down, _ = plants_downstream(geo["line"], geo["s_outlet"], pls)
    assert [d["id"] for d in down] == ["T2"] and abs(down[0]["dist_km"] - 8.0) < 0.01, down
    print("b_control selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ids", nargs="*"); ap.add_argument("--all", action="store_true")
    ap.add_argument("--countries", nargs="*"); ap.add_argument("--no-osm-plants", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.ids and not a.all:
        sys.exit("give --ids ... or --all")
    cand = hc.load_candidates(a.ids)
    if a.countries:
        cand = cand[cand.country.isin([c.upper() for c in a.countries])]
    allp = pd.read_csv(hc.AUTO / "stage_a_all.csv")
    allp = allp[allp.hyriv_id.notna()].astype({"hyriv_id": "int64"})
    import requests
    session, rows = requests.Session(), []
    for cc, grp in cand.groupby("country"):
        by_id = ro.rivers_for(cc).set_index("HYRIV_ID", drop=False)
        for i, r in enumerate(grp.itertuples(), 1):
            try:
                o = run_site(r, by_id, allp, session, use_osm=not a.no_osm_plants)
            except Exception as e:
                print(f"[{cc} {i}/{len(grp)}] {r.id}: FAILED {type(e).__name__}: {str(e)[:200]}", file=sys.stderr); continue
            nxt = (o.get("next_plants_downstream") or [{}])[0]
            print(f"[{cc} {i}/{len(grp)}] {r.id} {o['type']}", file=sys.stderr)
            rows.append({"id": r.id, "name": str(r.name)[:18], "type": o["type"], "next": (nxt.get("name") or nxt.get("id") or "")[:18],
                         "dist_km": nxt.get("dist_km"), "res_frac": o.get("reservoir_fraction"),
                         "lake_frac": o.get("lake_fraction"), "flags": "; ".join(o.get("flags", []))[:90]})
    t = pd.DataFrame(rows)
    with pd.option_context("display.width", 250, "display.max_colwidth", 90):
        print(t.to_string(index=False) if len(t) else "no sites done")
    if len(t):
        print("\n" + ", ".join(f"{k}: {v}" for k, v in t.type.value_counts().items()))


if __name__ == "__main__":
    main()
