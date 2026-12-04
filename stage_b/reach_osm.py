#!/usr/bin/env python3
"""Shared by stage_b/b_widths.py (step 7) and stage_b/b_control.py (step 5):

  site_geometry(row, by_id)   HydroRIVERS chain downstream of the plant, in the site's LOCAL UTM zone:
                              line (>= 16 km where the river allows), outlet point, 1 km reach, chain ids
  outlet_lonlat(row)          auto/stage_b/<id>/outlet.json if step 2 wrote one, else the snapped point
  osm_water_and_lines(bbox)   OSM water polygons and waterway=river/canal centrelines, one cached query per bbox
  refine_reach(geo, lines)    1 km reach along the OSM centreline instead of the coarse HydroRIVERS line
                              (Forsmo: HydroRIVERS runs 557 m from the OSM river polygon)
  osm_hydro_plants(line, ...) OSM power=plant / generator with hydro source within 500 m of a line, cached
Metric work never uses EPSG:3035: LAEA distorts lengths toward the edges of Europe.
Usage: python stage_b/reach_osm.py --selftest
"""
import json, pathlib, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hydro_common as hc  # noqa: E402

OUT = ROOT / "auto" / "stage_b"
TRACE_M = 16000          # line length traced downstream (15 km control window + margin)
BBOX_BUFFER_M = 1600     # around the 1 km reach: transects are 3 km long (04 width_at half=1500)
PLANT_AROUND_M = 500     # OSM plants within this distance of the downstream line
REFINE_MAX_M = 1000      # OSM river centreline must be this close to the outlet point
OVERPASS_PAUSE = 2.0


def rivers_for(cc):
    jrc = hc.load_jrc()
    return hc.load_hydrorivers(cc, hc.country_bbox(jrc[jrc.country_code == cc]))


def outlet_lonlat(row):
    """(lon, lat, source, verified). Step 2 (tailrace) is not built yet: then the snapped plant point."""
    f = OUT / row.id / "outlet.json"
    if f.exists():
        o = json.loads(f.read_text())
        return o["lon"], o["lat"], o["source"], bool(o.get("verified"))
    return float(row.snap_lon), float(row.snap_lat), hc.AUTO_TAG + " snapped plant point (HydroRIVERS)", False


def trace_ids(start_id, by_id, length_m=TRACE_M):
    """HYRIV_IDs from start_id following NEXT_DOWN until length_m (km from LENGTH_KM) or the river ends.
    Returns (ids, ended): ended=True if NEXT_DOWN hit 0 (sea / endorheic sink) before length_m."""
    ids, cur, dist = [], int(start_id), 0.0
    while cur and cur in by_id.index and dist < length_m:
        ids.append(cur)
        dist += float(by_id.at[cur, "LENGTH_KM"]) * 1000
        cur = int(by_id.at[cur, "NEXT_DOWN"])
    return ids, cur == 0


def site_geometry(row, by_id):
    """by_id: HydroRIVERS GeoDataFrame (EPSG:3035) indexed by HYRIV_ID. Everything returned is in local UTM."""
    import geopandas as gpd
    from shapely.geometry import Point
    lon, lat, src, verified = outlet_lonlat(row)
    crs = hc.utm_crs(lat, lon)
    ids, ended = trace_ids(int(row.hyriv_id), by_id)
    segs = gpd.GeoSeries([by_id.at[i, "geometry"] for i in ids], crs=hc.CRS_EU).to_crs(crs)
    line = hc.orient_chain(list(segs))
    p = gpd.GeoSeries([Point(lon, lat)], crs=4326).to_crs(crs).iloc[0]
    s0 = line.project(p)
    # where the plant really meets the river, for refine_reach: a verified outlet; else the JRC point for
    # tier-1 snaps (plant or dam at the river); else the snapped point (tier 2: JRC point is often an
    # underground powerhouse far from the river)
    ref, ref_src = p, "outlet" if verified else "snapped point"
    if not verified and getattr(row, "snap_tier", 1) == 1 and hasattr(row, "lon") and hasattr(row, "lat"):
        ref, ref_src = gpd.GeoSeries([Point(float(row.lon), float(row.lat))], crs=4326).to_crs(crs).iloc[0], "JRC plant point"
    reach = hc.downstream_piece(line, line.interpolate(s0))
    return {"crs": crs, "line": line, "outlet": line.interpolate(s0), "outlet_raw": p, "s_outlet": s0,
            "reach": reach, "chain_ids": ids, "river_ends": ended, "outlet_source": src, "outlet_verified": verified,
            "line_left_m": line.length - s0, "ref_point": ref, "ref_source": ref_src}


def to_lonlat_geom(geom, crs):
    import geopandas as gpd
    return gpd.GeoSeries([geom], crs=crs).to_crs(4326).iloc[0]


def bbox_lonlat(geom, crs, buffer_m=BBOX_BUFFER_M):
    w, s, e, n = to_lonlat_geom(geom.buffer(buffer_m), crs).bounds
    return tuple(round(v, 4) for v in (w, s, e, n))   # rounded so the cache key is stable


def _overpass_ok(data):
    rem = str(data.get("remark", "")) if isinstance(data, dict) else ""
    return f"Overpass remark: {rem[:150]}" if ("error" in rem.lower() or "timed out" in rem.lower()) else None


def overpass(query, session, rounds=3):
    """Cached Overpass query. Tries each mirror (2 quick attempts each), up to `rounds` rounds with a pause."""
    last = None
    for k in range(rounds):
        for url in hc.OVERPASS_MIRRORS:
            try:
                data, _ = hc.http_json(session, url, {"data": query}, subdir="overpass", pause=OVERPASS_PAUSE,
                                       timeout=150, valid=_overpass_ok, retries=2, cache_url=hc.OVERPASS_URL)
                return data
            except RuntimeError as e:
                last = f"{url}: {e}"
        time.sleep(30 * (k + 1))
    raise RuntimeError(f"all Overpass mirrors failed: {last}")


def water_polygons(data):
    """Overpass JSON (out geom) -> GeoDataFrame EPSG:4326 with columns reservoir, water, name.
    Same parsing as 04_auto_screen.overpass_water, which cannot be reused because it projects to SWEREF 99."""
    import geopandas as gpd
    from shapely.geometry import LineString, Polygon
    from shapely.ops import polygonize, unary_union
    rows = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        res = tags.get("water") == "reservoir" or tags.get("landuse") == "reservoir"
        pg = None
        if el["type"] == "way" and len(el.get("geometry", [])) >= 4:
            pts = [(q["lon"], q["lat"]) for q in el["geometry"]]
            if pts[0] == pts[-1]:
                pg = Polygon(pts).buffer(0)
        elif el["type"] == "relation":
            def ring(role):
                return [LineString([(q["lon"], q["lat"]) for q in m["geometry"]]) for m in el.get("members", [])
                        if m.get("role") == role and len(m.get("geometry", [])) >= 2]
            outer, inner = ring("outer"), ring("inner")
            if outer:
                pg = unary_union(list(polygonize(unary_union(outer))))
                if inner and not pg.is_empty:
                    pg = pg.difference(unary_union(list(polygonize(unary_union(inner)))))
                pg = pg.buffer(0)
        if pg is not None and not pg.is_empty:
            rows.append({"reservoir": res, "water": tags.get("water") or tags.get("waterway") or tags.get("landuse"),
                         "name": tags.get("name"), "osm": f"{el['type']}/{el['id']}", "geometry": pg})
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=4326) if rows else None


def waterway_lines(data):
    """OSM waterway=river/canal centrelines (drawn in flow direction by OSM convention), tunnels and
    culverts excluded. -> GeoDataFrame EPSG:4326 with osm, name, waterway, start_key, end_key."""
    import geopandas as gpd
    from shapely.geometry import LineString
    rows = []
    for el in data.get("elements", []):
        t = el.get("tags", {})
        if el["type"] != "way" or t.get("waterway") not in ("river", "canal") or len(el.get("geometry", [])) < 2:
            continue
        if t.get("tunnel") in ("yes", "culvert", "flooded") or t.get("culvert") == "yes":
            continue
        pts = [(q["lon"], q["lat"]) for q in el["geometry"]]
        rows.append({"osm": f"way/{el['id']}", "name": t.get("name"), "waterway": t["waterway"],
                     "start_key": (round(pts[0][0], 7), round(pts[0][1], 7)),
                     "end_key": (round(pts[-1][0], 7), round(pts[-1][1], 7)), "geometry": LineString(pts)})
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=4326) if rows else None


def osm_water_and_lines(bbox, session):
    """One cached Overpass query per site: water polygons (natural=water, riverbank, reservoir) and
    waterway=river/canal centrelines. -> (polygons or None, lines or None), EPSG:4326."""
    w, s, e, n = bbox
    b = f"({s},{w},{n},{e})"
    q = (f'[out:json][timeout:120];(way["natural"="water"]{b};relation["natural"="water"]{b};'
         f'way["waterway"="riverbank"]{b};relation["waterway"="riverbank"]{b};'
         f'way["landuse"="reservoir"]{b};relation["landuse"="reservoir"]{b};'
         f'way["waterway"~"^(river|canal)$"]{b};);out geom;')
    data = overpass(q, session)
    return water_polygons(data), waterway_lines(data)


def osm_water(bbox, session):
    return osm_water_and_lines(bbox, session)[0]


def refine_reach(geo, lines, max_d=REFINE_MAX_M, length=1000.0):
    """Replace the coarse HydroRIVERS reach by 1 km of the OSM river centreline, when there is one.

    Start way: nearest OSM waterway=river (else canal) within max_d of the outlet point. Chain downstream
    way by way (start node = previous end node; prefer the same name, then river over canal, then the
    longest). Rejected (HydroRIVERS kept, flagged) if the OSM line runs against the HydroRIVERS direction
    or ends far from the HydroRIVERS reach end (another river). Returns a copy of geo with reach, outlet,
    reach_source, reach_flags."""
    from shapely.geometry import LineString
    from shapely.ops import substring
    g = dict(geo); g["reach_source"] = "HydroRIVERS line (coarse, ~15 arc-seconds)"; g["reach_flags"] = []
    if lines is None or lines.empty:
        g["reach_flags"].append("no OSM river centreline nearby: reach follows the coarse HydroRIVERS line"); return g
    L = lines.to_crs(geo["crs"]).reset_index(drop=True)
    ref = geo.get("ref_point", geo["outlet_raw"])
    d = L.distance(ref)
    near = L[d <= max_d]
    if near.empty:
        g["reach_flags"].append(f"no OSM river centreline within {max_d:.0f} m of the outlet: reach follows HydroRIVERS")
        return g
    pool = near[near.waterway == "river"] if (near.waterway == "river").any() else near
    k = d[pool.index].idxmin()
    seq, seen = [k], {k}
    s_on = L.geometry[k].project(ref)
    total = L.geometry[k].length - s_on
    while total < length + 50 and len(seq) < 200:
        nxt = L[(L.start_key == L.end_key[seq[-1]]) & ~L.index.isin(seen)]
        if nxt.empty:
            break
        name = L.name[k]
        score = (nxt.name == name).astype(int) * 4 + (nxt.waterway == "river").astype(int) * 2
        j = (score * 1e9 + nxt.geometry.length).idxmax()
        seq.append(j); seen.add(j); total += L.geometry[j].length
    coords = []
    for j in seq:
        c = list(L.geometry[j].coords)
        coords += c[1:] if coords else c
    line = LineString(coords)
    s0 = line.project(ref)
    reach = substring(line, s0, min(s0 + length, line.length))
    if reach.geom_type != "LineString" or reach.length < 0.5 * length:
        g["reach_flags"].append(f"OSM centreline gives only {reach.length:.0f} m below the outlet: reach follows HydroRIVERS")
        return g
    hr = geo["line"]                       # the whole traced HydroRIVERS line, not just its 1 km reach
    a_, b_ = reach.interpolate(0), reach.interpolate(reach.length)
    back = hr.project(b_) < hr.project(a_) - 100 if reach.length > 300 else False
    touches = hr.distance(line) <= 200               # the OSM river meets the HydroRIVERS river somewhere
    off = not touches and hr.distance(b_) > 1.5 * max_d
    if back or off or reach.length < 0.5 * length:
        why = ("OSM centreline runs against the HydroRIVERS direction" if back else
               "OSM centreline leaves the HydroRIVERS river" if off else f"OSM centreline only {reach.length:.0f} m")
        g["reach_flags"].append(f"{why}: reach follows HydroRIVERS"); return g
    g["reach"], g["outlet"] = reach, line.interpolate(s0)
    g["reach_source"] = (f"OpenStreetMap waterway centreline ({', '.join(L.osm[j] for j in seq[:4])}"
                         f"{', ...' if len(seq) > 4 else ''}), starting {d[k]:.0f} m from the {geo.get('ref_source', 'outlet point')}")
    if reach.length < length - 50:
        g["reach_flags"].append(f"OSM centreline gives only {reach.length:.0f} m below the outlet")
    return g


def osm_hydro_plants(line, crs, session, around=PLANT_AROUND_M):
    """Hydro plants/generators within `around` m of the line. Returns list of (osm id, name, Point in crs)."""
    import geopandas as gpd
    from shapely.geometry import Point
    ll = to_lonlat_geom(line.simplify(150), crs)
    coords = ",".join(f"{y:.5f},{x:.5f}" for x, y in ll.coords)
    a = f"(around:{around},{coords})"
    q = (f'[out:json][timeout:120];(nwr["power"="plant"]["plant:source"="hydro"]{a};'
         f'nwr["power"="generator"]["generator:source"="hydro"]{a};);out center tags;')
    out = []
    for el in overpass(q, session).get("elements", []):
        c = el.get("center") or ({"lat": el["lat"], "lon": el["lon"]} if "lat" in el else None)
        if c:
            p = gpd.GeoSeries([Point(c["lon"], c["lat"])], crs=4326).to_crs(crs).iloc[0]
            out.append((f"osm:{el['type']}/{el['id']}", el.get("tags", {}).get("name"), p))
    return out


def synthetic_by_id(lat=63.27, lon=17.20, seg_km=(6.0, 6.0, 6.0), next_last=0):
    """A straight river running east from (lat, lon): segments of seg_km, HydroRIVERS-style, EPSG:3035."""
    import geopandas as gpd
    from shapely.geometry import LineString
    crs = hc.utm_crs(lat, lon)
    x0, y0 = gpd.GeoSeries.from_xy([lon], [lat], crs=4326).to_crs(crs).iloc[0].coords[0]
    segs, x = [], x0
    for km in seg_km:
        segs.append(LineString([(x, y0), (x + km * 1000, y0)])); x += km * 1000
    ids = list(range(1, len(segs) + 1))
    g = gpd.GeoDataFrame({"HYRIV_ID": ids, "NEXT_DOWN": ids[1:] + [next_last], "LENGTH_KM": list(seg_km),
                          "UPLAND_SKM": 20000.0, "DIS_AV_CMS": 450.0, "MAIN_RIV": 1, "DIST_DN_KM": 0.0},
                         geometry=segs, crs=crs).to_crs(hc.CRS_EU)
    return g.set_index("HYRIV_ID", drop=False), crs, (x0, y0)


def selftest():
    import types
    from shapely.geometry import Point
    by_id, crs, (x0, y0) = synthetic_by_id()
    ids, ended = trace_ids(1, by_id)
    assert ids == [1, 2, 3] and ended                       # 18 km of river, then the sea
    ids, ended = trace_ids(1, by_id, length_m=7000)
    assert ids == [1, 2] and not ended
    # outlet 500 m along segment 1: reach is 1000 m in local UTM and starts at the outlet
    import geopandas as gpd
    lon, lat = gpd.GeoSeries([Point(x0 + 500, y0 + 40)], crs=crs).to_crs(4326).iloc[0].coords[0]
    row = types.SimpleNamespace(id="T1", hyriv_id=1, snap_lon=lon, snap_lat=lat)
    g = site_geometry(row, by_id)
    assert g["crs"].to_epsg() == 32633 and abs(g["reach"].length - 1000) < 0.5, g["reach"].length
    assert abs(g["s_outlet"] - 500) < 1.0 and abs(g["line"].length - 18000) < 5 and not g["outlet_verified"]
    # Overpass parsing: closed way -> polygon; reservoir tag recognised; error remark is rejected
    data = {"elements": [{"type": "way", "id": 1, "tags": {"natural": "water", "water": "reservoir"},
                          "geometry": [{"lon": 0, "lat": 0}, {"lon": 1, "lat": 0}, {"lon": 1, "lat": 1}, {"lon": 0, "lat": 0}]},
                         {"type": "way", "id": 2, "tags": {"natural": "water"},
                          "geometry": [{"lon": 0, "lat": 0}, {"lon": 1, "lat": 0}]}]}
    w = water_polygons(data)
    assert len(w) == 1 and bool(w.reservoir.iloc[0]) and w.osm.iloc[0] == "way/1"
    assert _overpass_ok({"remark": "runtime error: Query timed out"}) and _overpass_ok({"elements": []}) is None
    # refine_reach: HydroRIVERS 600 m north of the real river; OSM centreline in two ways, drawn eastward
    def ways(y_off, reverse=False):
        xs = [(x0 - 300, x0 + 700), (x0 + 700, x0 + 3000)]
        pts = [gpd.GeoSeries([Point(a_, y0 + y_off), Point(b_, y0 + y_off)], crs=crs).to_crs(4326) for a_, b_ in xs]
        data = {"elements": [{"type": "way", "id": i + 10, "tags": {"waterway": "river", "name": "R"},
                              "geometry": [{"lon": q.x, "lat": q.y} for q in (pp[::-1] if reverse else pp)]}
                             for i, pp in enumerate(pts)]}
        if reverse:
            data["elements"] = data["elements"][::-1]
        return waterway_lines(data)
    by2, _, _ = synthetic_by_id()
    lon2, lat2 = gpd.GeoSeries([Point(x0 + 500, y0 - 600)], crs=crs).to_crs(4326).iloc[0].coords[0]
    row2 = types.SimpleNamespace(id="T2", hyriv_id=1, snap_lon=lon2, snap_lat=lat2)
    g2 = site_geometry(row2, by2)
    # outlet point 600 m south of the HydroRIVERS line, on the OSM river
    r = refine_reach(g2, ways(-600))
    assert r["reach_source"].startswith("OpenStreetMap") and abs(r["reach"].length - 1000) < 0.5, r["reach_source"]
    ys = [c[1] for c in r["reach"].coords]
    assert all(abs(y - (y0 - 600)) < 0.5 for y in ys) and abs(r["reach"].coords[0][0] - (x0 + 500)) < 0.5
    r = refine_reach(g2, ways(-600, reverse=True))
    assert r["reach_source"].startswith("HydroRIVERS") and "against" in r["reach_flags"][0], r["reach_flags"]
    # centreline that ends at the outlet point (Hojum case): zero-length piece -> HydroRIVERS, no crash
    r = refine_reach(g2, ways(-600).iloc[:1].assign(geometry=lambda d: d.geometry.apply(
        lambda ln: __import__("shapely.ops", fromlist=["substring"]).substring(ln, 0, ln.length * 0.4))))
    assert r["reach_source"].startswith("HydroRIVERS") and "only" in r["reach_flags"][0], r["reach_flags"]
    r = refine_reach(g2, None)
    assert r["reach_source"].startswith("HydroRIVERS") and r["reach_flags"]
    r = refine_reach(g2, ways(-2500))
    assert r["reach_source"].startswith("HydroRIVERS") and "within 1000 m" in r["reach_flags"][0]
    print("reach_osm selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        print(__doc__)
