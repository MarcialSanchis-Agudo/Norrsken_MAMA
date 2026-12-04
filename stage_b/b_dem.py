#!/usr/bin/env python3
"""Stage B, steps 3, 4, the level part of 5 and the slope part of 8: head, Q_max, tailwater level and
bed-slope prior from the Copernicus DEM GLO-30 water surface.

Source (verified 2026-12-04, no key): AWS open data bucket copernicus-dem-30m, one COG per 1 degree tile,
  https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N63_00_E017_00_DEM/<same>.tif
(the name says DSM, not DEM), float32 metres above EGM2008, EPSG:4326, 1 arc-second in latitude and 1 to
several arc-seconds in longitude depending on latitude. AUXFILES/..._WBM.tif is the water-body mask
(0 land, 1 ocean, 2 lake, 3 river); water bodies are flattened in the DEM, so the value on a water pixel
is the water surface on the acquisition days (TanDEM-X, 2011-2015), +-2 m. Only the window around the
river line is read (HTTP range requests through rasterio) and cached in cache/dem/.

Per candidate:
  head     DEM water surface every 100 m along the HydroRIVERS main stem from 10 km upstream of the plant
           to 3 km below it (local UTM). At each station: median of the 9 nearest WBM water pixels within
           600 m (the HydroRIVERS line is coarse), else the lowest ground within 600 m (valley floor,
           flagged). Smoothed with a 5-station running median, then the running minimum going downstream
           (water runs downhill; sampling errors are upward). Head = largest drop over at most 2 km of river, searched
           within 3 km of the plant. Cross-checked against H_implied (JRC annual GWh and the GloFAS mean
           flow) and JRC dam_height_m; flagged when they differ by more than 2x. The DEM wins unless it
           disagrees 2x with both others while those two agree: then H_implied wins.
  Q_max    P_MW*1e6 / (1000*9.81*H*0.9), kind derived.
  level_m  water level at the start of the 1 km reach (the reach of b_widths.py when widths.json exists,
           else the HydroRIVERS reach; an OSM centreline is sampled within 100 m only). SWORD v17c node within 300 m with SWOT observations: its 10th
           percentile water level (low water, kind measured) is used; else the DEM level (kind derived,
           +-2 m). Both are written. Legal dämningsgräns / sänkningsgräns: not scriptable, 05_agent_enrich.py.
  bed_slope  DEM water-surface drop over the reach / its length, lognormal; else 2e-4, kind assumption.
  suggested_outlet  the foot of the DEM step (not verified): where the tailwater starts.
Writes auto/stage_b/<id>/dem.json and dem_profile.csv. It does not touch downstream_control.json, priors.json
or outlet.json (other modules own them); stage C merges.
Usage:
  python stage_b/b_dem.py --selftest
  python stage_b/b_dem.py --ids H326 H716
  python stage_b/b_dem.py --all --countries SE [--no-sword]
"""
import argparse, json, math, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "stage_b"))
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import hydro_common as hc  # noqa: E402
import reach_osm as ro  # noqa: E402

DEM_BASE = "https://copernicus-dem-30m.s3.amazonaws.com"
DEM_NAME = "Copernicus DEM GLO-30 (AWS open data, copernicus-dem-30m)"
UP_M, DOWN_M, STEP_M = 10000.0, 3000.0, 100.0
SEARCH_M = 3000.0          # the step is searched this far either side of the plant
SPAN_M = 2000.0            # longest river distance over which the head may fall (dam + bypassed reach)
WATER_R_M, GROUND_R_M, K_NEAR = 600.0, 600.0, 9
REACH_R_M = 100.0          # an OSM centreline is on the river: look no further than this for its level
SMOOTH_N = 5
MIN_STEP_M = 2.0           # DEM water surfaces are +-2 m: smaller steps are noise
LEVEL_ERR_M = 2.0
SWORD_MAX_M, SWORD_MIN_OBS = 300.0, 5
SLOPE_DEFAULT, SLOPE_DEFAULT_GSD = 2e-4, 3.0
MIN_DROP_M = 0.3           # smaller drops over the reach are below what the DEM resolves
OUT = ROOT / "auto" / "stage_b"
CACHE = hc.CACHE / "dem"


# ---------------------------------------------------------------- pure logic (tested offline)

def tile_name(lat, lon):
    la, lo = math.floor(lat), math.floor(lon)
    return f"Copernicus_DSM_COG_10_{'N' if la >= 0 else 'S'}{abs(la):02d}_00_{'E' if lo >= 0 else 'W'}{abs(lo):03d}_00"


def tiles_for(bbox):
    w, s, e, n = bbox
    return [(la, lo) for la in range(math.floor(s), math.floor(n) + 1) for lo in range(math.floor(w), math.floor(e) + 1)]


def water_level(cloud, x, y, r_water=WATER_R_M, r_ground=GROUND_R_M, k=K_NEAR):
    """cloud: dict of arrays x, y (metres), z, w (WBM class). -> (level, kind). kind: water | ground | none."""
    d = np.hypot(cloud["x"] - x, cloud["y"] - y)
    m = (d <= r_water) & (cloud["w"] > 0) & np.isfinite(cloud["z"])
    if m.sum() >= 3:
        idx = np.flatnonzero(m)
        idx = idx[np.argsort(d[idx])[:k]]
        return float(np.median(cloud["z"][idx])), "water"
    g = (d <= r_ground) & np.isfinite(cloud["z"])
    if g.sum() >= 5:
        return float(np.percentile(cloud["z"][g], 1)), "ground"
    return float("nan"), "none"


def smooth(z, n=SMOOTH_N):
    z = np.asarray(z, float); h = n // 2
    out = np.full(len(z), np.nan)
    for i in range(len(z)):
        w = z[max(0, i - h): i + h + 1]
        if np.isfinite(w).any():
            out[i] = np.nanmedian(w)
    return out


def envelope(z):
    """Water runs downhill, and the sampling errors are almost all upward (a station whose river is not in
    the water mask reads the valley side): keep the running minimum going downstream."""
    z = np.asarray(z, float)
    return np.minimum.accumulate(np.where(np.isfinite(z), z, np.inf))


def head_step(s, z, s_plant, search=SEARCH_M, span=SPAN_M):
    """Largest water-surface drop over at most `span` m of river within `search` m of the plant.
    s: distance along the river (downstream positive), z: smoothed levels. The pair is then tightened onto the step and
    the two levels are medians of 5 stations. -> dict(head, s_top, s_foot, z_top, z_foot, background) or None."""
    s, z = np.asarray(s, float), np.asarray(z, float)
    idx = [i for i in range(len(s)) if abs(s[i] - s_plant) <= search and np.isfinite(z[i])]
    pairs = [(z[i] - z[j], s[j] - s[i], i, j) for a, i in enumerate(idx) for j in idx[a + 1:] if s[j] - s[i] <= span]
    if not pairs:
        return None
    _, _, i, j = max(pairs, key=lambda p: (p[0], -p[1]))
    # tighten: move the top downstream and the foot upstream while the level stays within 1 m (noise)
    while i + 1 < j and np.isfinite(z[i + 1]) and z[i + 1] >= z[i] - 1.0:
        i += 1
    while j - 1 > i and np.isfinite(z[j - 1]) and z[j - 1] <= z[j] + 1.0:
        j -= 1
    # levels: median of up to 5 stations above the top and below the foot, so one noisy station does not set the head
    z_top, z_foot = float(np.nanmedian(z[max(0, i - 4): i + 1])), float(np.nanmedian(z[j: j + 5]))
    drop = z_top - z_foot
    # fall of the river over the same distance elsewhere on the profile (natural slope, not the plant)
    n = max(1, int(round((s[j] - s[i]) / (s[1] - s[0])))) if len(s) > 1 else 1
    other = [z[a] - z[a + n] for a in range(len(s) - n) if (a + n <= i or a >= j) and np.isfinite(z[a]) and np.isfinite(z[a + n])]
    return {"head": float(drop), "s_top": float(s[i]), "s_foot": float(s[j]), "z_top": z_top, "z_foot": z_foot,
            "background": float(np.median(other)) if other else None}


def differ(a, b, factor=2.0):
    return max(a, b) / min(a, b) > factor


def choose_head(dem, h_imp, dam, min_step=MIN_STEP_M):
    """-> (head or None, method: dem | h_implied | dam_height | None, flags)."""
    ok = lambda v: v is not None and not pd.isna(v) and v > 0   # noqa: E731
    h_imp, dam = (h_imp if ok(h_imp) else None), (dam if ok(dam) else None)
    flags = []
    if ok(dem) and dem >= min_step:
        bad = [(n, v) for n, v in (("H_implied", h_imp), ("JRC dam_height_m", dam)) if v and differ(dem, v)]
        if len(bad) == 2 and not differ(h_imp, dam):
            flags.append(f"DEM step {dem:.1f} m differs more than 2x from both H_implied {h_imp:.1f} m and JRC dam height "
                         f"{dam:.1f} m, which agree: H_implied used (the outlet may be far from the plant point)")
            return h_imp, "h_implied", flags
        flags += [f"DEM step {dem:.1f} m and {n} {v:.1f} m differ by more than 2x" for n, v in bad]
        if h_imp is None and dam is None:
            flags.append("head not cross-checked: no JRC annual generation and no dam height")
        return dem, "dem", flags
    flags.append("no DEM water-surface step of at least 2 m near the plant" if ok(dem) or dem == 0 else "no DEM profile at the plant")
    if h_imp:
        if dam and differ(h_imp, dam):
            flags.append(f"H_implied {h_imp:.1f} m and JRC dam height {dam:.1f} m differ by more than 2x")
        return h_imp, "h_implied", flags
    if dam:
        flags.append("head taken as the JRC dam height: a dam is not the same as the head")
        return dam, "dam_height", flags
    flags.append("head unknown")
    return None, None, flags


def q_max(p_mw, head):
    if head is None or p_mw is None or pd.isna(p_mw) or head <= 0:
        return None
    return p_mw * 1e6 / (hc.RHO * hc.G * head * hc.ETA)


def slope_prior(drop, length, src, step_in_reach=False, on_water=True):
    """Lognormal bed-slope prior from the water-surface drop over the reach, else the 2e-4 assumption."""
    why = None
    if drop is None or not np.isfinite(drop) or length < 300:
        why = "no DEM water surface along the reach"
    elif step_in_reach:
        why = f"DEM drop {drop:.1f} m over the reach includes the plant's step"
    elif drop < MIN_DROP_M:
        why = f"DEM drop {drop:.2f} m over {length:.0f} m is below what the DEM resolves"
    if why:
        return {"dist": "lognormal", "median": SLOPE_DEFAULT, "gsd": SLOPE_DEFAULT_GSD, "kind": "assumption",
                "source": f"{hc.AUTO_TAG} assumption 2e-4 ({why})"}
    gsd = float(np.clip(math.exp(0.5 / drop), 1.3, 3.0))     # +-0.5 m on the drop between two flattened levels
    note = "gsd from +-0.5 m on the drop"
    if not on_water:
        gsd, note = max(gsd, 2.5), "an end of the reach has no WBM water pixel (lowest DEM ground used): gsd widened to 2.5"
    return {"dist": "lognormal", "median": round(drop / length, 6), "gsd": round(gsd, 2), "kind": "derived",
            "source": f"{hc.AUTO_TAG} water-surface drop {drop:.2f} m over {length:.0f} m, {src}; water-surface slope "
                      f"used as bed slope; {note}"}


def choose_level(dem_level, sword, dem_src):
    """sword: dict(node_id, dist_m, wse_obs_p10, wse_obs_p50, n_obs) or None. -> level block."""
    out = {"level_m": None, "kind": None, "source": None, "used": None,
           "dem_level_m": None if dem_level is None or not np.isfinite(dem_level) else round(dem_level, 2), "sword": sword,
           "legal_levels": "dämningsgräns / sänkningsgräns not scriptable at scale: null; 05_agent_enrich.py for the top sites",
           "flags": []}
    p10 = (sword or {}).get("wse_obs_p10")
    if p10 is not None and (sword.get("n_obs") or 0) >= SWORD_MIN_OBS:
        out.update(level_m=round(p10, 2), kind="measured", used="sword_p10",
                   source=f"{hc.AUTO_TAG} SWORD v17c node {sword['node_id']} ({sword['dist_m']:.0f} m from the reach start): "
                          f"10th percentile of {sword['n_obs']} SWOT water-level observations (low water)")
        ref = sword.get("wse_obs_p50") or p10
        if out["dem_level_m"] is not None and abs(ref - out["dem_level_m"]) > 3:
            out["flags"].append(f"SWORD median level {ref:.1f} m and DEM level {out['dem_level_m']:.1f} m differ by more than 3 m")
    elif out["dem_level_m"] is not None:
        out.update(level_m=out["dem_level_m"], kind="derived", used="dem",
                   source=f"{hc.AUTO_TAG} {dem_src}; level on the acquisition days (2011-2015), not low water; +-{LEVEL_ERR_M:g} m")
    else:
        out["flags"].append("no water level at the reach start (no DEM water surface, no SWORD node)")
    return out


# ---------------------------------------------------------------- geometry

def main_upstream(by_id):
    """NEXT_DOWN -> HYRIV_ID of the upstream segment with the largest drained area (the main stem)."""
    t = by_id.sort_values("UPLAND_SKM").drop_duplicates("NEXT_DOWN", keep="last")
    return dict(zip(t.NEXT_DOWN.astype(int), t.HYRIV_ID.astype(int)))


def profile_line(row, by_id, up_of, up_m=UP_M, down_m=DOWN_M):
    """Main-stem line through the plant in local UTM, running downstream. -> (line, s_plant, crs, plant point)."""
    import geopandas as gpd
    from shapely.geometry import Point
    lat, lon = float(row.snap_lat), float(row.snap_lon)
    crs = hc.utm_crs(lat, lon)
    start = int(row.hyriv_id)
    down, _ = ro.trace_ids(start, by_id, down_m + float(by_id.at[start, "LENGTH_KM"]) * 1000)
    up, cur, dist = [], start, 0.0
    while dist < up_m and cur in up_of:
        cur = up_of[cur]; up.append(cur); dist += float(by_id.at[cur, "LENGTH_KM"]) * 1000
    ids = up[::-1] + down
    segs = gpd.GeoSeries([by_id.at[i, "geometry"] for i in ids], crs=hc.CRS_EU).to_crs(crs)
    line = hc.orient_chain(list(segs))
    p = gpd.GeoSeries([Point(lon, lat)], crs=4326).to_crs(crs).iloc[0]
    return line, line.project(p), crs, p


def reach_line(row, by_id, crs):
    """The 1 km reach: b_widths.py's (widths.json) when it exists, else the HydroRIVERS reach.
    -> (line, source, fine): fine=True for an OSM centreline, which is sampled within REACH_R_M only."""
    import geopandas as gpd
    from shapely.geometry import LineString
    f = OUT / row.id / "widths.json"
    if f.exists():
        w = json.loads(f.read_text())
        if len(w.get("reach_lonlat") or []) >= 2:
            ln = gpd.GeoSeries([LineString(w["reach_lonlat"])], crs=4326).to_crs(crs).iloc[0]
            osm = str(w.get("reach_source", "")).startswith("OpenStreetMap")
            return ln, "reach of b_widths.py (" + str(w.get("reach_source", "")).split(",")[0].split(" (")[0] + ")", osm
    geo = ro.site_geometry(row, by_id)
    return gpd.GeoSeries([geo["reach"]], crs=geo["crs"]).to_crs(crs).iloc[0], "HydroRIVERS reach from the snapped plant point", False


# ---------------------------------------------------------------- DEM access (network, cached)

def _tile_window(la, lo, bbox, session):
    """One tile's DEM and WBM inside bbox -> dict(z, w, lon, lat) 1-D arrays, or None (no tile: sea)."""
    w, s, e, n = bbox
    name = tile_name(la, lo)
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{name}_{w:.2f}_{s:.2f}_{e:.2f}_{n:.2f}.npz"
    miss = CACHE / f"{name}.missing"
    if miss.exists():
        return None
    if not f.exists():
        import rasterio
        from rasterio.windows import Window, from_bounds
        url = f"{DEM_BASE}/{name}_DEM/{name}_DEM.tif"
        r = session.head(url, timeout=60)
        if r.status_code in (403, 404):
            miss.write_text(f"{r.status_code} {url}\n"); return None
        r.raise_for_status()
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
                          GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2", GDAL_HTTP_USERAGENT=hc.USER_AGENT):
            with rasterio.open(url) as ds:
                win = from_bounds(w, s, e, n, ds.transform).round_offsets().round_lengths()
                win = win.intersection(Window(0, 0, ds.width, ds.height))
                z = ds.read(1, window=win).astype("float32")
                tr = ds.window_transform(win)
                if ds.nodata is not None:
                    z[z == ds.nodata] = np.nan
            try:
                with rasterio.open(f"{DEM_BASE}/{name}_DEM/AUXFILES/{name}_WBM.tif") as ds:
                    wb = ds.read(1, window=win).astype("uint8")
            except Exception:
                wb = np.full(z.shape, 255, "uint8")          # 255: no mask for this tile
        np.savez_compressed(f, z=z, w=wb, tr=np.array([tr.c, tr.a, tr.f, tr.e]))
    d = np.load(f)
    z, wb, (x0, dx, y0, dy) = d["z"], d["w"], d["tr"]
    if z.size == 0:
        return None
    cols, rows = np.meshgrid(np.arange(z.shape[1]), np.arange(z.shape[0]))
    return {"z": z.ravel(), "w": wb.ravel(), "lon": (x0 + (cols + 0.5) * dx).ravel(), "lat": (y0 + (rows + 0.5) * dy).ravel()}


def fetch_cloud(geoms, crs, session, buffer_m=700.0):
    """DEM pixels around the given UTM geometries as a point cloud in that CRS. -> (cloud or None, flags)."""
    from pyproj import Transformer
    from shapely.ops import unary_union
    w, s, e, n = ro.to_lonlat_geom(unary_union(geoms).buffer(buffer_m), crs).bounds
    bbox = (math.floor(w * 100) / 100, math.floor(s * 100) / 100, math.ceil(e * 100) / 100, math.ceil(n * 100) / 100)
    parts = [t for t in (_tile_window(la, lo, bbox, session) for la, lo in tiles_for(bbox)) if t is not None]
    if not parts:
        return None, ["no Copernicus DEM tile here"]
    c = {k: np.concatenate([p[k] for p in parts]) for k in ("z", "w", "lon", "lat")}
    flags = []
    if (c["w"] == 255).all():
        c["w"] = np.zeros_like(c["w"]); flags.append("no water-body mask for this tile: levels are the lowest ground near the line")
    else:
        c["w"] = np.where(c["w"] == 255, 0, c["w"])
    c["x"], c["y"] = Transformer.from_crs(4326, crs, always_xy=True).transform(c["lon"], c["lat"])
    return c, flags


# ---------------------------------------------------------------- per site

def sample_line(cloud, line, s_values, r=WATER_R_M):
    pts = [line.interpolate(float(s)) for s in s_values]
    res = [water_level(cloud, p.x, p.y, r, r) for p in pts]
    return np.array([r[0] for r in res]), [r[1] for r in res], pts


def sword_at(nodes_ll, pt, crs, max_d=SWORD_MAX_M):
    """Nearest SWORD node with SWOT water levels within max_d of pt (UTM) -> dict or None."""
    if nodes_ll is None or not len(nodes_ll):
        return None
    box = ro.to_lonlat_geom(pt.buffer(max_d + 200), crs)
    near = nodes_ll[nodes_ll.intersects(box)]
    near = near[near.wse_obs_p10.notna()]
    if near.empty:
        return None
    near = near.to_crs(crs)
    d = near.distance(pt)
    if d.min() > max_d:
        return None
    n = near.loc[d.idxmin()]
    f = lambda v: None if pd.isna(v) else round(float(v), 2)   # noqa: E731
    return {"node_id": int(n.node_id), "dist_m": round(float(d.min()), 0), "wse_obs_p10": f(n.wse_obs_p10),
            "wse_obs_p50": f(n.wse_obs_p50), "n_obs": None if pd.isna(n.n_obs) else int(n.n_obs), "wse_prior_m": f(n.wse)}


def glofas_mean(site_id):
    f = OUT / site_id / "flow_glofas.json"
    if f.exists():
        q = json.loads(f.read_text()).get("Q_mean_m3s")
        if q:
            return float(q), "GloFAS v4 mean 2010-2024 (b_flow_glofas.py)"
    return None, None


def run_site(row, by_id, up_of, session, sword=None, cloud_fn=fetch_cloud, write=True):
    num = lambda v: None if v is None or pd.isna(v) else float(v)   # noqa: E731
    line, s_p, crs, _ = profile_line(row, by_id, up_of)
    reach, reach_src, fine = reach_line(row, by_id, crs)
    cloud, flags = cloud_fn([line, reach], crs, session)
    epsg = crs.to_epsg()
    dem_src = f"{DEM_NAME}, water surface from WBM water pixels, local UTM EPSG:{epsg}"

    # ---- head: profile along the main stem
    s = np.arange(max(0.0, s_p - UP_M), min(line.length, s_p + DOWN_M) + 1, STEP_M)
    step, prof, pts = None, None, []
    if cloud is not None and len(s) >= 5:
        z, kinds, pts = sample_line(cloud, line, s)
        zs = envelope(smooth(z))
        zs[~np.isfinite(zs)] = np.nan
        prof = pd.DataFrame({"s_m": np.round(s - s_p, 0), "z_m": np.round(z, 2), "z_smooth_m": np.round(zs, 2), "kind": kinds})
        step = head_step(s - s_p, zs, 0.0)
        if s_p - s[0] < UP_M - 500:
            flags.append(f"river line starts {s_p - s[0]:.0f} m upstream of the plant (headwater segment)")
        if s[-1] - s_p < DOWN_M - 500:
            flags.append(f"river line ends {s[-1] - s_p:.0f} m below the plant (sea or sink)")
    q_gl, q_src = glofas_mean(row.id)
    q_mean = q_gl or num(getattr(row, "Q_mean_hr", None))
    q_src = q_src or "HydroRIVERS DIS_AV_CMS (no GloFAS file yet)"
    gwh, dam = num(getattr(row, "avg_annual_generation_GWh", None)), num(getattr(row, "dam_height_m", None))
    h_imp = hc.h_implied(gwh, q_mean)
    head, method, hflags = choose_head(step["head"] if step else None, h_imp, dam)
    flags += hflags
    suggested = None
    if step and method == "dem":
        k_top, k_foot = (int(np.argmin(np.abs(prof.s_m - step[k]))) for k in ("s_top", "s_foot"))
        if "ground" in (prof.kind[k_top], prof.kind[k_foot]):
            flags.append("head step uses the valley floor, not WBM water pixels, at one end")
        near = prof[prof.s_m.abs() <= SEARCH_M]
        if (near.kind != "water").mean() > 0.5:
            flags.append(f"{(near.kind != 'water').mean():.0%} of the stations within 3 km of the plant have no WBM water pixel "
                         f"within {WATER_R_M:.0f} m: profile there is the valley floor")
        if abs(step["s_top"]) >= SEARCH_M - STEP_M or abs(step["s_foot"]) >= SEARCH_M - STEP_M:
            flags.append("head step touches the edge of the 3 km search window: the fall may continue beyond it")
        if step["background"] is not None and step["background"] > 0.3 * step["head"]:
            flags.append(f"steep river: it falls {step['background']:.1f} m over the same distance elsewhere on the profile; "
                         f"part of the step may be natural slope")
        lon, lat = hc.to_lonlat(pts[k_foot].x, pts[k_foot].y, crs)
        suggested = {"lat": round(lat, 6), "lon": round(lon, 6), "verified": False, "s_below_plant_m": step["s_foot"],
                     "source": f"{hc.AUTO_TAG} foot of the DEM water-surface step on the HydroRIVERS line (coarse, +-300 m); "
                               f"a tailrace tunnel may end elsewhere"}
    src = {"dem": f"{hc.AUTO_TAG} DEM water-surface step {step['z_top']:.1f} -> {step['z_foot']:.1f} m between "
                  f"{step['s_top']:+.0f} and {step['s_foot']:+.0f} m along the river from the plant; {dem_src}; +-3 m" if step else None,
           "h_implied": f"{hc.AUTO_TAG} H_implied = annual_GWh*1e9/8760/(1000*9.81*0.9*Q_mean), JRC {gwh} GWh, Q_mean {q_mean} m3/s ({q_src})",
           "dam_height": f"{hc.AUTO_TAG} JRC dam_height_m", None: None}[method]
    head = None if head is None else round(head, 1)          # Q_max uses the head as written
    qm = q_max(num(row.installed_capacity_MW), head)

    # ---- level at the reach start, slope over the reach
    L = float(reach.length)
    lvl0 = drop = None
    on_water = True
    step_in_reach = False
    if cloud is not None and L > 0:
        rs = np.arange(0, L + 1, STEP_M)
        rz, rk, _ = sample_line(cloud, reach, rs, REACH_R_M if fine else WATER_R_M)
        fin = np.isfinite(rz)
        if fin[0]:
            lvl0 = float(rz[0])
            if rk[0] != "water":
                flags.append("level at the reach start is the lowest DEM ground near the line, not a WBM water pixel")
        if fin[0] and fin[-1]:
            drop = float(rz[0] - rz[-1])
            on_water = rk[0] == "water" and rk[-1] == "water"
            if head and method == "dem" and drop >= max(MIN_STEP_M, 0.3 * head):
                step_in_reach = True
                flags.append(f"the reach falls {drop:.1f} m in 1 km: it starts above the tailwater (outlet not verified); "
                             f"see suggested_outlet, {step['s_foot']:+.0f} m along the river from the plant")
            elif drop < -1.0:
                flags.append(f"DEM water surface rises {-drop:.1f} m along the reach (DEM noise or wrong direction)")
    sw = sword_at(sword, reach.interpolate(0), crs)
    level = choose_level(lvl0, sw, dem_src)
    if sword is None:
        level["sword_note"] = "SWORD not loaded (--no-sword)"
    flags += level.pop("flags")
    slope = slope_prior(drop, L, f"{DEM_NAME} along the {reach_src}", step_in_reach, on_water)

    out = {"id": row.id, "utm_epsg": epsg,
           "plant": {"head_m": None if head is None else round(head, 1), "head_source": src, "head_method": method,
                     "head_dem_m": round(step["head"], 1) if step else None,
                     "head_implied_m": None if h_imp is None else round(h_imp, 1), "dam_height_m": dam,
                     "headwater_level_m": round(step["z_top"], 1) if step else None,
                     "tailwater_level_m": round(step["z_foot"], 1) if step else None},
           "Q_max_m3s": {"value": None if qm is None else round(qm, 1), "kind": "derived",
                         "source": None if qm is None else f"{hc.AUTO_TAG} P_MW*1e6/(1000*9.81*H*0.9), JRC {row.installed_capacity_MW:g} MW, "
                                                           f"H {head:.1f} m ({method})"},
           "downstream_control_level": level, "reach_source": reach_src,
           "reach_drop_m": None if drop is None else round(drop, 2),
           "priors": {"bed_slope": slope}, "suggested_outlet": suggested, "flags": flags}
    if write:
        d = OUT / row.id; d.mkdir(parents=True, exist_ok=True)
        (d / "dem.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
        if prof is not None:
            prof.to_csv(d / "dem_profile.csv", index=False)
    return out


# ---------------------------------------------------------------- selftest (offline)

def synthetic_cloud(x0, y0, x_step, z_up=72.0, z_down=42.0, slope=1e-3, off=250.0, length=18000.0):
    """30 m pixels: a 90 m wide channel `off` m north of the line y=y0, banks 20 to 60 m higher, noise 1 m.
    Water level z_up above x_step, z_down below it, then falling with `slope`."""
    rng = np.random.default_rng(1)
    xs, ys = np.meshgrid(np.arange(x0 - 500, x0 + length + 500, 30.0), np.arange(y0 - 700, y0 + 900, 30.0))
    xs, ys = xs.ravel(), ys.ravel()
    water = np.abs(ys - (y0 + off)) <= 45
    lvl = np.where(xs < x_step, z_up, z_down - slope * (xs - x_step))
    z = np.where(water, lvl, lvl + 20 + 0.1 * np.abs(ys - (y0 + off)) + rng.normal(0, 1, xs.size))
    return {"x": xs, "y": ys, "z": z.astype("float32"), "w": np.where(water, 3, 0).astype("uint8")}


def selftest():
    import types
    import geopandas as gpd
    from shapely.geometry import LineString, Point
    assert tile_name(63.27, 17.2) == "Copernicus_DSM_COG_10_N63_00_E017_00"
    assert tile_name(-0.5, -3.2) == "Copernicus_DSM_COG_10_S01_00_W004_00"
    assert tiles_for((16.95, 63.2, 17.1, 63.3)) == [(63, 16), (63, 17)]
    # 1. synthetic profile with a known 30 m step 400 m below the plant, noise 0.5 m, one 8 m outlier
    rng = np.random.default_rng(0)
    s = np.arange(-10000, 3001, 100.0)
    z = np.where(s < 400, 72.0, 42.0) - 2e-4 * (s + 10000) + rng.normal(0, 0.5, s.size)
    z[30] += 8
    st = head_step(s, smooth(z), 0.0)
    assert abs(st["head"] - 30) < 1.5 and 200 <= st["s_top"] <= 400 and 400 <= st["s_foot"] <= 600, st
    assert abs(st["background"]) < 1, st
    # a step 6 km upstream belongs to another plant: not found from here
    z2 = np.where(s < -6000, 72.0, 42.0) + 0 * s
    assert head_step(s, smooth(z2), 0.0)["head"] < 0.5
    # 2. which method wins
    assert choose_head(30, 29, 25)[:2] == (30, "dem") and not choose_head(30, 29, 25)[2]
    h, m, fl = choose_head(30, 3, 25)
    assert (h, m) == (30, "dem") and any("H_implied" in f for f in fl)          # one outlier: DEM kept, flagged
    h, m, fl = choose_head(4, 60, 55)
    assert (h, m) == (60, "h_implied") and "agree" in fl[0]                      # DEM against two that agree
    assert choose_head(0.4, 12, None)[:2] == (12, "h_implied")
    assert choose_head(None, None, 17)[:2] == (17, "dam_height")
    h, m, fl = choose_head(None, float("nan"), None)
    assert h is None and m is None and "head unknown" in fl
    # 3. Q_max
    assert abs(q_max(155, 30) - 155e6 / (1000 * 9.81 * 30 * 0.9)) < 1e-9 and abs(q_max(155, 30) - 585.2) < 0.1
    assert q_max(155, None) is None
    # 4. slope prior
    p = slope_prior(1.0, 1000, "x")
    assert p["kind"] == "derived" and p["median"] == 1e-3 and p["dist"] == "lognormal" and p["source"].startswith(hc.AUTO_TAG)
    assert slope_prior(1.0, 1000, "x", on_water=False)["gsd"] == 2.5
    for bad in (slope_prior(0.0, 1000, "x"), slope_prior(None, 1000, "x"), slope_prior(12.0, 1000, "x", step_in_reach=True)):
        assert bad["kind"] == "assumption" and bad["median"] == 2e-4, bad
    # 5. level: SWORD 10th percentile when a node with enough observations exists, else the DEM
    sw = {"node_id": 1, "dist_m": 80.0, "wse_obs_p10": 9.4, "wse_obs_p50": 10.1, "n_obs": 12}
    lv = choose_level(10.5, sw, "DEM")
    assert lv["level_m"] == 9.4 and lv["kind"] == "measured" and lv["used"] == "sword_p10" and lv["dem_level_m"] == 10.5
    lv = choose_level(10.5, None, "DEM")
    assert lv["level_m"] == 10.5 and lv["kind"] == "derived" and lv["used"] == "dem" and "+-2 m" in lv["source"]
    assert choose_level(10.5, dict(sw, n_obs=2), "DEM")["used"] == "dem"
    assert any("differ" in f for f in choose_level(20.0, sw, "DEM")["flags"])
    lv = choose_level(None, None, "DEM")
    assert lv["level_m"] is None and lv["flags"]
    # 6. sampler: a station 250 m from the channel reads the water level, not the bank
    by_id, crs, (x0, y0) = ro.synthetic_by_id()
    cloud = synthetic_cloud(x0, y0, x0 + 12400)
    lvl, kind = water_level(cloud, x0 + 5000, y0)
    assert kind == "water" and abs(lvl - 72) < 0.01, (lvl, kind)
    dry = dict(cloud, w=np.zeros_like(cloud["w"]))
    lvl, kind = water_level(dry, x0 + 5000, y0)
    assert kind == "ground" and 71 < lvl < 100, (lvl, kind)
    assert list(envelope([10, 50, 9, 9.5, np.nan, 3])) == [10, 10, 9, 9, 9, 3]
    # 7. the main stem is followed upstream, not a tributary
    trib = gpd.GeoDataFrame({"HYRIV_ID": [9], "NEXT_DOWN": [3], "LENGTH_KM": [6.0], "UPLAND_SKM": [900.0], "DIS_AV_CMS": [20.0],
                             "MAIN_RIV": [1], "DIST_DN_KM": [0.0]},
                            geometry=[LineString([(x0 + 12000, y0 + 6000), (x0 + 12000, y0)])], crs=crs).to_crs(hc.CRS_EU)
    by2 = pd.concat([by_id, trib.set_index("HYRIV_ID", drop=False)])
    up_of = main_upstream(by2)
    assert up_of[3] == 2 and up_of[2] == 1
    # 8. end to end, no network: plant at 12 km, dam 400 m below it, 30 m step, tailwater falling 1e-3
    ll = gpd.GeoSeries([Point(x0 + 12000, y0), Point(x0 + 13000, y0)], crs=crs).to_crs(4326)
    row = types.SimpleNamespace(id="__selftest__", hyriv_id=3, snap_lon=ll[0].x, snap_lat=ll[0].y, lon=ll[0].x, lat=ll[0].y,
                                snap_tier=1, installed_capacity_MW=155.0, avg_annual_generation_GWh=753.0, dam_height_m=25.0,
                                Q_mean_hr=300.0)
    line, s_p, _, _ = profile_line(row, by2, up_of)
    assert abs(s_p - 12000) < 1 and abs(line.length - 18000) < 1, (s_p, line.length)
    o = run_site(row, by2, up_of, None, cloud_fn=lambda g, c, s_: (cloud, []), write=False)
    assert abs(o["plant"]["head_m"] - 30) < 1 and o["plant"]["head_method"] == "dem", o["plant"]
    assert abs(o["Q_max_m3s"]["value"] - q_max(155, o["plant"]["head_m"])) < 0.1 and o["Q_max_m3s"]["kind"] == "derived"
    assert o["priors"]["bed_slope"]["kind"] == "assumption" and any("above the tailwater" in f for f in o["flags"]), o["flags"]
    assert 300 <= o["suggested_outlet"]["s_below_plant_m"] <= 700 and o["suggested_outlet"]["verified"] is False
    assert o["downstream_control_level"]["used"] == "dem" and abs(o["downstream_control_level"]["level_m"] - 72) < 0.1
    row.snap_lon, row.snap_lat = ll[1].x, ll[1].y           # outlet below the dam: level 42 - 0.6, slope 1e-3
    o = run_site(row, by2, up_of, None, cloud_fn=lambda g, c, s_: (cloud, []), write=False)
    b = o["priors"]["bed_slope"]
    assert b["kind"] == "derived" and abs(b["median"] - 1e-3) < 1e-4, b
    assert abs(o["downstream_control_level"]["level_m"] - 41.4) < 0.2 and abs(o["plant"]["head_m"] - 30) < 1.5, o
    assert not (OUT / "__selftest__").exists()
    # no DEM at all: head falls back to H_implied, nothing invented
    o = run_site(row, by2, up_of, None, cloud_fn=lambda g, c, s_: (None, ["no Copernicus DEM tile here"]), write=False)
    assert o["plant"]["head_method"] == "h_implied" and o["downstream_control_level"]["level_m"] is None
    assert o["priors"]["bed_slope"]["kind"] == "assumption"
    print("b_dem selftest ok")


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
    session, rows = requests.Session(), []
    session.headers["User-Agent"] = hc.USER_AGENT
    jrc = hc.load_jrc()
    for cc, grp in cand.groupby("country"):
        by_id = ro.rivers_for(cc).set_index("HYRIV_ID", drop=False)
        up_of = main_upstream(by_id)
        sword = None if a.no_sword else hc.load_sword_nodes(cc, hc.country_bbox(jrc[jrc.country_code == cc]))
        for i, r in enumerate(grp.itertuples(), 1):
            try:
                o = run_site(r, by_id, up_of, session, sword)
            except Exception as e:
                print(f"[{cc} {i}/{len(grp)}] {r.id}: FAILED {type(e).__name__}: {str(e)[:200]}", file=sys.stderr); continue
            p, lv = o["plant"], o["downstream_control_level"]
            print(f"[{cc} {i}/{len(grp)}] {r.id} head {p['head_m']} m ({p['head_method']})", file=sys.stderr)
            rows.append({"id": r.id, "name": str(r.name)[:16], "MW": r.installed_capacity_MW, "head": p["head_m"], "by": p["head_method"],
                         "H_dem": p["head_dem_m"], "H_impl": p["head_implied_m"], "dam": p["dam_height_m"],
                         "Qmax": o["Q_max_m3s"]["value"], "level": lv["level_m"], "lvl_by": lv["used"], "dem_lvl": lv["dem_level_m"],
                         "slope": o["priors"]["bed_slope"]["median"], "slope_kind": o["priors"]["bed_slope"]["kind"],
                         "n_flags": len(o["flags"])})
    t = pd.DataFrame(rows)
    with pd.option_context("display.width", 250):
        print(t.to_string(index=False) if len(t) else "no sites done")
    if len(t):
        print("\nhead by: " + ", ".join(f"{k}: {v}" for k, v in t.by.value_counts(dropna=False).items())
              + "; level by: " + ", ".join(f"{k}: {v}" for k, v in t.lvl_by.value_counts(dropna=False).items())
              + f"; slope derived at {int((t.slope_kind == 'derived').sum())} of {len(t)}")


if __name__ == "__main__":
    main()
