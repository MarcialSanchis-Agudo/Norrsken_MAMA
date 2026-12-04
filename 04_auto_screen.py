#!/usr/bin/env python3
"""Automatic stage-1 screen of every Swedish hydropower plant in the JRC database (no hand work).

For each plant it:
  1. snaps the JRC point onto the largest HydroRIVERS river line within SNAP_M metres,
  2. picks the SMHI S-HYPE subcatchment whose drained area best matches HydroRIVERS at that point
     (this fixes the Forsmo case, where the river runs through a small side catchment), and checks
     S-HYPE mean flow against HydroRIVERS mean flow,
  3. traces the river 1 km downstream and measures water width every 200 m from OpenStreetMap water
     polygons (three transects 25 m apart per station; their spread is width_sd_m),
  4. guesses downstream control: reservoir if the reach lies in an OSM reservoir or another plant sits
     within NEXT_PLANT_KM downstream, otherwise free (always marked as an assumption),
  5. ranks sites by section-mean unit discharge q = Q50 / width against the 6.5 m2/s the criterion needs
     (5 m depth x 1.3 m/s).

Depth is NOT known anywhere in open data, so no site can be "suitable" from this screen alone: the
best class is "promising", which means "worth the depth survey".

Usage:
  pip install pandas pyproj requests xlrd geopandas shapely pyogrio
  python 04_auto_screen.py --selftest
  python 04_auto_screen.py                         # all SE plants >= 10 MW, writes auto/screen_all.csv
  python 04_auto_screen.py --ids H716 H326 --min-mw 0
  python 04_auto_screen.py --write-sites           # also writes sites/<id>/reach.csv where none exists

Inputs are downloaded once and cached in cache/. Outputs go to auto/ and never overwrite hand-made files.
UNTESTED against live data when written: HydroRIVERS download and field names, Overpass responses,
SMHI Excel columns. The geometry and ranking logic is covered by --selftest.
"""
import argparse, importlib.util, json, math, pathlib, sys, time, zipfile

import pandas as pd

HERE = pathlib.Path(__file__).resolve().parent
CACHE = pathlib.Path("cache"); OUT = pathlib.Path("auto")
HYDRORIVERS_URL = "https://data.hydrosheds.org/file/HydroRIVERS/HydroRIVERS_v10_eu_shp.zip"
OVERPASS = "https://overpass-api.de/api/interpreter"
SE_BBOX_LONLAT = (10.5, 55.0, 24.3, 69.2)
SNAP_M = 500            # search radius for the river line
REACH_M = 1000          # length downstream to analyse
STATIONS = [0, 200, 400, 600, 800, 1000]
Q_NEED = 5.0 * 1.3      # m2/s unit discharge the criterion implies
NEXT_PLANT_KM = 15      # another plant this close downstream -> reach is probably its reservoir
AREA_TOL = 1.5          # SMHI vs HydroRIVERS drained-area ratio accepted without a flag
FLOW_TOL = 2.0          # S-HYPE vs HydroRIVERS mean-flow ratio accepted without a flag


def load_sites_module():
    spec = importlib.util.spec_from_file_location("sites01", HERE / "01_sites.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


# ---------------------------------------------------------------- pure logic (tested offline)

def pick_by_area(chain, target_km2, tol=AREA_TOL):
    """Index of the SMHI subcatchment whose total drained area is closest (in log ratio) to target.
    Returns (index, ratio, ok)."""
    tot = [c["up_km2"] + c["area_km2"] for c in chain]
    errs = [abs(math.log(max(t, 1e-6) / max(target_km2, 1e-6))) for t in tot]
    k = min(range(len(tot)), key=errs.__getitem__)
    ratio = tot[k] / max(target_km2, 1e-6)
    return k, ratio, (1 / tol) <= ratio <= tol


def classify(q50, width_m, flags):
    """Section-mean unit discharge against the 6.5 m2/s the criterion needs. The local zone can do
    better than the section mean (thalweg), hence the generous 'possible' band."""
    if q50 is None or width_m is None or not (width_m > 0) or pd.isna(width_m):
        return None, "uncertain"
    ratio = (q50 / width_m) / Q_NEED
    if ratio >= 1.0:
        cls = "promising"
    elif ratio >= 0.5:
        cls = "possible"
    else:
        cls = "unlikely"
    if flags and cls != "unlikely":
        cls += " (check flags)"
    return ratio, cls


def orient_chain(lines):
    """lines: list of shapely LineStrings in downstream order (seg0 contains the plant). Returns one
    LineString running downstream, flipping any segment whose end does not meet the next one."""
    from shapely.geometry import LineString, Point
    coords = []
    for i, ln in enumerate(lines):
        c = list(ln.coords)
        if i + 1 < len(lines):
            nxt = lines[i + 1]
            end_d = Point(c[-1]).distance(nxt); start_d = Point(c[0]).distance(nxt)
            if start_d < end_d:
                c = c[::-1]
        elif coords:
            if Point(c[-1]).distance(Point(coords[-1])) < Point(c[0]).distance(Point(coords[-1])):
                c = c[::-1]
        if coords and c[0] == coords[-1]:
            c = c[1:]
        coords += c
    return LineString(coords)


def downstream_piece(line, start_pt, length=REACH_M):
    from shapely.ops import substring
    s0 = line.project(start_pt)
    return substring(line, s0, min(s0 + length, line.length))


def width_at(water, centre, tangent_angle, half=1500.0, max_off=150.0):
    """Width of the water body across the river at `centre`. water: shapely (Multi)Polygon in metres."""
    from shapely.geometry import LineString
    nx, ny = -math.sin(tangent_angle), math.cos(tangent_angle)
    tr = LineString([(centre.x - half * nx, centre.y - half * ny), (centre.x + half * nx, centre.y + half * ny)])
    hit = tr.intersection(water)
    parts = [g for g in getattr(hit, "geoms", [hit]) if not g.is_empty and g.length > 0]
    if not parts:
        return None
    best = min(parts, key=lambda g: g.distance(centre))
    return best.length if best.distance(centre) <= max_off else None


def widths_along(reach, water, stations=STATIONS, jitter=25.0):
    rows = []
    for s in stations:
        vals = []
        for ds in (-jitter, 0.0, jitter):
            t = min(max(s + ds, 0.0), reach.length)
            p = reach.interpolate(t)
            a = reach.interpolate(min(t + 5, reach.length)); b = reach.interpolate(max(t - 5, 0))
            ang = math.atan2(a.y - b.y, a.x - b.x)
            w = width_at(water, p, ang)
            if w is not None:
                vals.append(w)
        if vals:
            m = sum(vals) / len(vals)
            sd = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5
            rows.append((s, round(m, 1), round(max(sd, 0.05 * m), 1)))   # floor sd at 5 % of width
        else:
            rows.append((s, None, None))
    return rows


# ---------------------------------------------------------------- data access (needs internet)

def get_hydrorivers():
    import geopandas as gpd, requests
    CACHE.mkdir(exist_ok=True)
    pq = CACHE / "hydrorivers_se_3006.parquet"
    if pq.exists():
        return gpd.read_parquet(pq)
    z = CACHE / "HydroRIVERS_v10_eu_shp.zip"
    if not z.exists():
        print("downloading HydroRIVERS Europe (large, once)...", file=sys.stderr)
        with requests.get(HYDRORIVERS_URL, stream=True, timeout=600) as r:
            r.raise_for_status()
            with open(z, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
    shp = [n for n in zipfile.ZipFile(z).namelist() if n.endswith(".shp")][0]
    g = gpd.read_file(f"zip://{z}!{shp}", bbox=SE_BBOX_LONLAT)
    need = {"HYRIV_ID", "NEXT_DOWN", "UPLAND_SKM", "DIS_AV_CMS"}
    missing = need - set(g.columns)
    if missing:
        sys.exit(f"HydroRIVERS columns missing: {missing}; found {list(g.columns)}")
    g = g[list(need) + ["geometry"]].to_crs(3006)
    g.to_parquet(pq)
    return g


def overpass_water(bbox_lonlat, session):
    """Water polygons (EPSG:3006) inside bbox from OSM: natural=water (incl. reservoirs) and riverbanks."""
    import geopandas as gpd
    from shapely.geometry import LineString, Polygon
    from shapely.ops import polygonize, unary_union
    key = "_".join(f"{v:.4f}" for v in bbox_lonlat)
    cf = CACHE / "osm" / f"{key}.json"; cf.parent.mkdir(parents=True, exist_ok=True)
    if cf.exists():
        data = json.loads(cf.read_text())
    else:
        w, s, e, n = bbox_lonlat
        q = f"""[out:json][timeout:90];
(way["natural"="water"]({s},{w},{n},{e}); relation["natural"="water"]({s},{w},{n},{e});
 way["waterway"="riverbank"]({s},{w},{n},{e}); relation["waterway"="riverbank"]({s},{w},{n},{e});
 way["landuse"="reservoir"]({s},{w},{n},{e}); relation["landuse"="reservoir"]({s},{w},{n},{e}););
out geom;"""
        for attempt in range(4):
            r = session.post(OVERPASS, data={"data": q}, timeout=180)
            if r.status_code in (429, 504):
                time.sleep(10 * (attempt + 1)); continue
            r.raise_for_status(); data = r.json(); break
        else:
            raise RuntimeError("Overpass busy")
        cf.write_text(json.dumps(data))
    polys, reservoir = [], []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        is_res = tags.get("water") == "reservoir" or tags.get("landuse") == "reservoir"
        if el["type"] == "way" and len(el.get("geometry", [])) >= 4:
            pts = [(p["lon"], p["lat"]) for p in el["geometry"]]
            if pts[0] == pts[-1]:
                pg = Polygon(pts).buffer(0); polys.append(pg); reservoir.append(is_res)
        elif el["type"] == "relation":
            outer = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]]) for m in el.get("members", [])
                     if m.get("role") == "outer" and len(m.get("geometry", [])) >= 2]
            inner = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]]) for m in el.get("members", [])
                     if m.get("role") == "inner" and len(m.get("geometry", [])) >= 2]
            pg = unary_union(list(polygonize(unary_union(outer)))) if outer else None
            if pg is not None and not pg.is_empty:
                if inner:
                    holes = unary_union(list(polygonize(unary_union(inner))))
                    pg = pg.difference(holes)
                polys.append(pg.buffer(0)); reservoir.append(is_res)
    if not polys:
        return None, None
    g = gpd.GeoDataFrame({"reservoir": reservoir}, geometry=polys, crs=4326).to_crs(3006)
    return unary_union(list(g.geometry)), (unary_union(list(g[g.reservoir].geometry)) if g.reservoir.any() else None)


# ---------------------------------------------------------------- per plant

def analyse(plant, rivers, sindex, by_id, plants_snapped, s01, session, with_flow=True):
    import geopandas as gpd
    from shapely.geometry import Point
    from pyproj import Transformer
    to3006 = Transformer.from_crs(4326, 3006, always_xy=True)
    to4326 = Transformer.from_crs(3006, 4326, always_xy=True)
    flags = []
    p = Point(*to3006.transform(plant.lon, plant.lat))
    cand_idx = list(sindex.query(p.buffer(SNAP_M)))
    cand = rivers.iloc[cand_idx]
    cand = cand[cand.distance(p) <= SNAP_M]
    if cand.empty:
        return {"flags": "no river line within %d m" % SNAP_M}
    big = cand[cand.UPLAND_SKM >= 0.5 * cand.UPLAND_SKM.max()]          # main-stem segments near the plant
    seg = big.loc[big.distance(p).idxmin()]                                # nearest of them
    if (cand.UPLAND_SKM < seg.UPLAND_SKM / 2).any() and (cand.distance(p).min() < seg.geometry.distance(p) - 50):
        flags.append("near confluence: a smaller river is closer than the big one")
    snap = seg.geometry.interpolate(seg.geometry.project(p))
    out = {"snap_dist_m": round(p.distance(snap)), "hr_upland_km2": float(seg.UPLAND_SKM),
           "hr_qmean_m3s": float(seg.DIS_AV_CMS), "hyriv_id": int(seg.HYRIV_ID)}

    # downstream chain, up to NEXT_PLANT_KM
    chain_ids, cur, dist = [], int(seg.HYRIV_ID), 0.0
    while cur and cur in by_id.index and dist < NEXT_PLANT_KM * 1000:
        chain_ids.append(cur); dist += by_id.loc[cur].geometry.length; cur = int(by_id.loc[cur].NEXT_DOWN)
    line = orient_chain([by_id.loc[i].geometry for i in chain_ids])
    reach = downstream_piece(line, snap)
    if reach.geom_type != "LineString" or reach.length < 1:
        return {"flags": "could not trace the river downstream (line direction or river end)"} | out
    out["reach_len_m"] = round(reach.length)
    if reach.length < REACH_M - 50:
        flags.append("river line shorter than 1 km downstream (sea or lake outlet)")
    nxt = [pid for pid, hid in plants_snapped.items() if hid in chain_ids[1:] and pid != plant.id]
    out["next_plant_downstream"] = ",".join(nxt)

    # SMHI subcatchment by drained-area match, then flow
    lat, lon = to4326.transform(snap.x, snap.y)[::-1]
    if with_flow:
        try:
            river, ch = s01.smhi_chain(lat, lon, steps=4, session=session)
            if ch:
                k, ratio, ok = pick_by_area(ch, out["hr_upland_km2"])
                out |= {"smhi_river": river, "subid": ch[k]["subid"], "point_subid": ch[0]["subid"],
                        "area_ratio_smhi_hr": round(ratio, 2)}
                if not ok:
                    flags.append(f"SMHI vs HydroRIVERS drained area ratio {ratio:.2f}")
                OUT.joinpath(plant.id).mkdir(parents=True, exist_ok=True)
                q = s01.fetch_discharge(ch[k]["subid"], OUT / plant.id, session)
                q.to_csv(OUT / plant.id / "discharge.csv", index=False)
                st = s01.flow_stats(q.Q_m3s)
                out |= {"Q_mean": round(st["Q_mean"], 1), "Q50": round(st["Q50"], 1), "Q95": round(st["Q95_exceeded"], 1)}
                fr = st["Q_mean"] / max(out["hr_qmean_m3s"], 1e-6)
                out["flow_ratio_shype_hr"] = round(fr, 2)
                if not (1 / FLOW_TOL <= fr <= FLOW_TOL):
                    flags.append(f"S-HYPE vs HydroRIVERS mean flow ratio {fr:.2f}")
            else:
                flags.append("no SMHI subcatchment at snapped point")
        except Exception as e:
            flags.append(f"SMHI failed: {str(e)[:80]}")
    if "Q50" not in out:   # fall back to HydroRIVERS long-term mean as a rough median
        out["Q50"] = round(0.8 * out["hr_qmean_m3s"], 1); flags.append("Q50 from HydroRIVERS mean x 0.8 (rough)")

    # widths from OSM
    minx, miny, maxx, maxy = reach.buffer(1600).bounds
    (w_, s_), (e_, n_) = to4326.transform(minx, miny), to4326.transform(maxx, maxy)
    try:
        water, res = overpass_water((w_, s_, e_, n_), session)
    except Exception as e:
        water, res = None, None; flags.append(f"OSM failed: {str(e)[:60]}")
    rows = widths_along(reach, water) if water is not None else [(s, None, None) for s in STATIONS]
    ws = [w for _, w, _ in rows if w]
    out["width_median_m"] = round(sorted(ws)[len(ws) // 2], 1) if ws else None
    out["width_n"] = len(ws)
    if len(ws) < 4:
        flags.append(f"only {len(ws)} of 6 widths measured")
    in_res = res is not None and res.contains(reach.interpolate(0.5, normalized=True))
    out["downstream_control"] = "reservoir" if (in_res or nxt) else "free"
    out["control_basis"] = "OSM reservoir polygon" if in_res else (f"plant {nxt[0]} within {NEXT_PLANT_KM} km downstream" if nxt else "no reservoir or plant found downstream")

    ratio, cls = classify(out.get("Q50"), out.get("width_median_m"), flags)
    out["q_ratio"] = None if ratio is None else round(ratio, 2)
    out["class"] = cls
    out["flags"] = "; ".join(flags)
    out["_reach_rows"] = rows; out["_reach_geom"] = reach
    return out


def selftest():
    from shapely.geometry import LineString, Point, Polygon
    # drained-area match picks the main stem (Forsmo: point in 14548, main stem 14467)
    ch = [dict(up_km2=1286, area_km2=5), dict(up_km2=20367, area_km2=18), dict(up_km2=20500, area_km2=20)]
    k, r, ok = pick_by_area(ch, 20200)
    assert k == 1 and ok, (k, r)
    # orientation: second segment digitised backwards
    a = LineString([(0, 0), (500, 0)]); b = LineString([(1200, 0), (500, 0)])
    ln = orient_chain([a, b])
    assert ln.coords[0] == (0, 0) and ln.coords[-1] == (1200, 0) and abs(ln.length - 1200) < 1e-9
    piece = downstream_piece(ln, Point(100, 30))
    assert abs(piece.length - 1000) < 1e-9 and piece.coords[0][0] == 100
    # widths: straight river 80 m wide, centreline offset 10 m from the middle
    water = Polygon([(-100, -30), (2000, -30), (2000, 50), (-100, 50)])
    rows = widths_along(piece, water)
    assert all(abs(w - 80) < 1e-6 for _, w, _ in rows), rows
    # a lake nearby but not touching the transect centre is ignored when farther than max_off
    lake = Polygon([(300, 400), (600, 400), (600, 700), (300, 700)])
    rows2 = widths_along(piece, water.union(lake))
    assert all(abs(w - 80) < 1e-6 for _, w, _ in rows2)
    # classification
    assert classify(650, 80, [])[1] == "promising"      # q = 8.1 m2/s
    assert classify(300, 80, [])[1] == "possible"       # q = 3.75
    assert classify(100, 80, [])[1] == "unlikely"       # q = 1.25
    assert classify(650, None, [])[1] == "uncertain"
    print("selftest ok")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-mw", type=float, default=10); ap.add_argument("--ids", nargs="*")
    ap.add_argument("--no-flow", action="store_true", help="skip SMHI (HydroRIVERS mean only)")
    ap.add_argument("--write-sites", action="store_true", help="write sites/<id>/reach.csv where none exists")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    import geopandas as gpd, requests
    from shapely.geometry import Point
    from pyproj import Transformer
    s01 = load_sites_module(); session = requests.Session()
    session.headers["User-Agent"] = "hydrokinetic-screen/0.1 (hackathon research script)"
    rivers = get_hydrorivers().reset_index(drop=True); sindex = rivers.sindex
    by_id = rivers.set_index("HYRIV_ID")
    jrc = s01.load_jrc(); jrc = jrc[jrc.country_code == "SE"]
    to3006 = Transformer.from_crs(4326, 3006, always_xy=True)
    plants_snapped = {}   # every SE plant -> HydroRIVERS id, for "next plant downstream"
    for r in jrc.itertuples():
        p = Point(*to3006.transform(r.lon, r.lat))
        c = rivers.iloc[list(sindex.query(p.buffer(SNAP_M)))]
        c = c[c.distance(p) <= SNAP_M]
        if len(c):
            big = c[c.UPLAND_SKM >= 0.5 * c.UPLAND_SKM.max()]
            plants_snapped[r.id] = int(big.loc[big.distance(p).idxmin()].HYRIV_ID)
    todo = jrc[jrc.installed_capacity_MW >= a.min_mw]
    if a.ids:
        todo = jrc[jrc.id.isin(a.ids)]
    OUT.mkdir(exist_ok=True); rows, reaches = [], []
    for i, r in enumerate(todo.itertuples(), 1):
        print(f"[{i}/{len(todo)}] {r.id} {r.name[:30]}", file=sys.stderr)
        res = analyse(r, rivers, sindex, by_id, plants_snapped, s01, session, with_flow=not a.no_flow)
        rr, geom = res.pop("_reach_rows", None), res.pop("_reach_geom", None)
        rows.append({"id": r.id, "name": r.name.split(" ")[0], "P_MW": r.installed_capacity_MW,
                     "annual_GWh": r.avg_annual_generation_GWh} | res)
        if rr:
            sd = OUT / r.id; sd.mkdir(parents=True, exist_ok=True)
            rc = pd.DataFrame(rr, columns=["s_m", "width_m", "width_sd_m"])
            rc["source"] = "OpenStreetMap water polygons, 3 transects 25 m apart; auto, " + time.strftime("%Y-%m-%d")
            rc.to_csv(sd / "reach.csv", index=False)
            if a.write_sites:
                target = pathlib.Path("sites") / r.id / "reach.csv"
                if target.parent.exists() and not target.exists():
                    rc.to_csv(target, index=False)
        if geom is not None:
            reaches.append({"id": r.id, "geometry": geom})
        time.sleep(1.0)   # be polite to Overpass and SMHI
    t = pd.DataFrame(rows)
    t["class"] = t["class"].fillna("uncertain") if "class" in t else "uncertain"
    t["flags"] = t["flags"].fillna("") if "flags" in t else ""
    order = {"promising": 0, "promising (check flags)": 1, "possible": 2, "possible (check flags)": 3, "uncertain": 4, "unlikely": 5}
    t["_o"] = t["class"].map(order).fillna(9)
    t = t.sort_values(["_o", "q_ratio"], ascending=[True, False]).drop(columns="_o")
    t.to_csv(OUT / "screen_all.csv", index=False)
    if reaches:
        gpd.GeoDataFrame(reaches, crs=3006).to_crs(4326).to_file(OUT / "reaches.geojson", driver="GeoJSON")
    cols = [c for c in ["id", "name", "P_MW", "Q50", "width_median_m", "q_ratio", "class", "downstream_control", "flags"] if c in t]
    print(t[cols].head(25).to_string(index=False))
    print(f"\n{(t['class'].str.startswith('promising')).sum()} promising, {(t['class'].str.startswith('possible')).sum()} possible, "
          f"{(t.flags.astype(str).str.len() > 0).sum()} with flags -> look at flagged promising/possible sites only")


if __name__ == "__main__":
    main()
