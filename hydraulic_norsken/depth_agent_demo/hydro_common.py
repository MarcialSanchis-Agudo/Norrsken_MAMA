#!/usr/bin/env python3
"""Shared helpers for the Europe-wide block 1 pipeline (06_stage_a_candidates.py, stage_b/*, stage C).

  load_jrc()                 JRC hydro-power database, cached in cache/jrc/
  load_hydrorivers(cc, bbox) HydroRIVERS v1.0 Europe for one country's bounding box, EPSG:3035, cached per country
  snap_point(...)            step 1: plant point -> river segment (rule documented in the function)
  utm_crs(lat, lon)          local UTM zone, for anything measured in metres along the 1 km reach
  http_json(...)             polite cached GET with retry and backoff
  load_candidates(ids)       the ONLY way stage B gets sites: refuses ids that are not in auto/candidates.csv
  protect_site_json / protect_priors / reach_is_hand_made
                             never overwrite hand-entered values (rules in each function)
  flow_stats, classify, orient_chain, downstream_piece, widths_along, width_at
                             re-used unchanged from 01_sites.py and 04_auto_screen.py

Every automatic source string starts with AUTO_TAG ("auto:"), which is how hand-entered values are told apart.
Usage: python hydro_common.py --selftest        (offline)
       python hydro_common.py --check-fields    (reads only the HydroRIVERS header; downloads the zip if missing)
"""
import copy, hashlib, importlib.util, json, math, pathlib, sys, time, zipfile

import pandas as pd

HERE = pathlib.Path(__file__).resolve().parent
CACHE = HERE / "cache"
AUTO = HERE / "auto"
SITES = HERE / "sites"
CANDIDATES_CSV = AUTO / "candidates.csv"

JRC_URL = ("https://raw.githubusercontent.com/energy-modelling-toolkit/hydro-power-database/master/"
           "data/jrc-hydro-power-plant-database.csv")
HYDRORIVERS_URL = "https://data.hydrosheds.org/file/HydroRIVERS/HydroRIVERS_v10_eu_shp.zip"
SWORD_ZIP_URL = "https://zenodo.org/api/records/22259077/files/SWORD_v17c_parquet.zip/content"   # CC-BY 4.0
SWORD_EU_NODES = "parquet/sword_EU_v17c_nodes.parquet"   # 295 MB compressed inside the 3.7 GB zip (range-fetched)
SWORD_NODE_COLS = ["node_id", "reach_id", "x", "y", "width", "width_var", "n_chan_max", "lakeflag", "wse",
                   "width_obs_p10", "width_obs_p50", "width_obs_p90", "width_obs_mad", "n_obs",
                   "wse_obs_p10", "wse_obs_p50", "river_name"]
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OVERPASS_MIRRORS = ["https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter",
                    OVERPASS_URL]   # same OSM data; tried in turn on 429/5xx (main server was at capacity 2026-12-04)
HR_FIELDS = ["HYRIV_ID", "NEXT_DOWN", "MAIN_RIV", "DIST_DN_KM", "UPLAND_SKM", "DIS_AV_CMS", "LENGTH_KM"]  # checked 2026-12-04
CRS_EU = 3035                 # LAEA Europe: snapping and per-country cache only, not for reach lengths
USER_AGENT = "hydrokinetic-screening-research/0.2 (non-commercial)"
AUTO_TAG = "auto:"

G, RHO, ETA = 9.81, 1000.0, 0.9
SNAP_M = 500                  # search radius for the river line (tier 1)
FAR_SNAP_M = 2000             # tier 2: rivers >= Q_MIN only, flagged (Filip, 2026-12-04)
Q_MIN = 20.0                  # m3/s; stage A drops smaller rivers, and a river this big is never "a side stream"
Q_NEED = 5.0 * 1.3            # m2/s unit discharge the criterion implies
YEARS = (2010, 2024)
BBOX_PAD_DEG = 0.3            # around a country's plants, so 15 km downstream traces stay inside


# ---------------------------------------------------------------- re-used code (imported, not copied)

def _load(fname, modname):
    spec = importlib.util.spec_from_file_location(modname, HERE / fname)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


_m01 = _load("01_sites.py", "sites01")
_m04 = _load("04_auto_screen.py", "auto04")
flow_stats = _m01.flow_stats              # Q95 = flow exceeded 95 % of the time (5th percentile)
classify = _m04.classify
orient_chain = _m04.orient_chain
downstream_piece = _m04.downstream_piece
widths_along = _m04.widths_along
width_at = _m04.width_at
pick_by_area = _m04.pick_by_area          # SMHI validation only
smhi_chain = _m01.smhi_chain              # SMHI validation only
fetch_smhi_discharge = _m01.fetch_discharge


# ---------------------------------------------------------------- downloads

def download(url, dest, timeout=900):
    dest = pathlib.Path(dest)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    import requests
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"downloading {url} (once) ...", file=sys.stderr)
    with requests.get(url, stream=True, timeout=timeout, headers={"User-Agent": USER_AGENT}) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    tmp.rename(dest)
    return dest


def load_jrc():
    p = download(JRC_URL, CACHE / "jrc" / "jrc-hydro-power-plant-database.csv")
    d = pd.read_csv(p)
    need = {"id", "name", "installed_capacity_MW", "type", "country_code", "lat", "lon",
            "dam_height_m", "avg_annual_generation_GWh"}
    if need - set(d.columns):
        sys.exit(f"JRC columns missing: {need - set(d.columns)}")
    return d


def hydrorivers_shp():
    z = download(HYDRORIVERS_URL, CACHE / "hydrorivers" / "HydroRIVERS_v10_eu_shp.zip")
    out = CACHE / "hydrorivers" / "shp"
    shp = list(out.rglob("*.shp"))
    if not shp:
        print("extracting HydroRIVERS (once) ...", file=sys.stderr)
        with zipfile.ZipFile(z) as zf:
            zf.extractall(out)
        shp = list(out.rglob("*.shp"))
    return shp[0]


def check_hydrorivers_fields():
    import pyogrio
    info = pyogrio.read_info(hydrorivers_shp())
    fields = list(info["fields"])
    missing = [f for f in HR_FIELDS if f not in fields]
    return fields, missing


def country_bbox(plants, pad=BBOX_PAD_DEG):
    """lon/lat bbox of a country's plants plus a margin (no country-boundary download needed)."""
    return (float(plants.lon.min() - pad), float(plants.lat.min() - pad),
            float(plants.lon.max() + pad), float(plants.lat.max() + pad))


def fetch_zip_member(url, member, dest):
    """Download ONE member of a remote zip with HTTP range requests (central directory + one byte range),
    so the rest of the archive is never transferred. Supports stored and deflated members."""
    import requests, zlib
    dest = pathlib.Path(dest)
    if dest.exists() and dest.stat().st_size > 0:
        return dest

    class _Remote:   # minimal file object for zipfile: only used to read the central directory
        def __init__(self, s, u):
            r = s.head(u, allow_redirects=True, timeout=60); r.raise_for_status()
            self.s, self.u, self.size, self.pos = s, r.url, int(r.headers["Content-Length"]), 0
        def seekable(self): return True
        def tell(self): return self.pos
        def seek(self, off, whence=0):
            self.pos = off if whence == 0 else (self.pos + off if whence == 1 else self.size + off); return self.pos
        def read(self, n=-1):
            end = self.size - 1 if n is None or n < 0 else min(self.pos + n, self.size) - 1
            if end < self.pos:
                return b""
            r = self.s.get(self.u, headers={"Range": f"bytes={self.pos}-{end}"}, timeout=120); r.raise_for_status()
            self.pos = end + 1; return r.content

    s = requests.Session(); s.headers["User-Agent"] = USER_AGENT
    rf = _Remote(s, url)
    info = zipfile.ZipFile(rf).getinfo(member)
    rf.seek(info.header_offset); hdr = rf.read(30)
    start = info.header_offset + 30 + int.from_bytes(hdr[26:28], "little") + int.from_bytes(hdr[28:30], "little")
    end = start + info.compress_size - 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"downloading {member} ({info.compress_size / 1e6:.0f} MB) from {url} (once) ...", file=sys.stderr)
    for attempt in range(4):      # Zenodo stalls now and then: short read timeout and start over (a deflate stream cannot resume)
        dec = zlib.decompressobj(-15) if info.compress_type == zipfile.ZIP_DEFLATED else None
        try:
            with s.get(rf.u, headers={"Range": f"bytes={start}-{end}"}, stream=True, timeout=(30, 90)) as r, open(tmp, "wb") as f:
                r.raise_for_status()
                for chunk in r.iter_content(1 << 20):
                    f.write(dec.decompress(chunk) if dec else chunk)
                if dec:
                    f.write(dec.flush())
            break
        except (requests.ConnectionError, requests.Timeout) as e:
            if attempt == 3:
                raise
            print(f"download stalled ({type(e).__name__}), retry {attempt + 1}/3 ...", file=sys.stderr); time.sleep(10)
    if tmp.stat().st_size != info.file_size:
        raise RuntimeError(f"{member}: got {tmp.stat().st_size} bytes, expected {info.file_size}")
    tmp.rename(dest)
    return dest


def load_sword_nodes(cc, bbox):
    """SWORD v17c nodes (about every 200 m on rivers wider than ~30 m) inside bbox (lon/lat), cached per country.
    Missing values (-9999) become NaN. Returns a GeoDataFrame in EPSG:4326."""
    import geopandas as gpd, numpy as np, pyarrow.parquet as pq
    out = CACHE / "sword" / f"sword_nodes_{cc}.parquet"
    if out.exists():
        return gpd.read_parquet(out)
    f = fetch_zip_member(SWORD_ZIP_URL, SWORD_EU_NODES, CACHE / "sword" / "sword_EU_v17c_nodes.parquet")
    cols = pq.read_schema(f).names
    missing = [c for c in SWORD_NODE_COLS if c not in cols]
    if missing:
        sys.exit(f"SWORD node columns missing: {missing}; found {cols}")
    w, s_, e, n = bbox
    t = pq.read_table(f, columns=SWORD_NODE_COLS,
                      filters=[("x", ">=", w), ("x", "<=", e), ("y", ">=", s_), ("y", "<=", n)]).to_pandas()
    num = [c for c in SWORD_NODE_COLS if c not in ("node_id", "reach_id", "river_name")]
    t[num] = t[num].astype(float).where(t[num].astype(float) > -9998, np.nan)
    g = gpd.GeoDataFrame(t, geometry=gpd.points_from_xy(t.x, t.y), crs=4326)
    g.to_parquet(out)
    return g


def load_hydrorivers(cc, bbox):
    import geopandas as gpd
    pq = CACHE / "hydrorivers" / f"hr_{cc}_{CRS_EU}.parquet"
    if pq.exists():
        return gpd.read_parquet(pq)
    shp = hydrorivers_shp()
    fields, missing = check_hydrorivers_fields()
    if missing:
        sys.exit(f"HydroRIVERS fields missing: {missing}; found {fields}")
    g = gpd.read_file(shp, bbox=bbox, columns=HR_FIELDS, engine="pyogrio")
    g = g[HR_FIELDS + ["geometry"]].to_crs(CRS_EU).reset_index(drop=True)
    g.to_parquet(pq)
    return g


# ---------------------------------------------------------------- step 1: snap to river

def snap_point(p, rivers, sindex, snap_m=SNAP_M, q_keep=Q_MIN, far_m=FAR_SNAP_M):
    """p: shapely Point in EPSG:3035. rivers: GeoDataFrame in EPSG:3035 with HR_FIELDS.

    Tier 1 (within snap_m): a segment is eligible if it drains >= 0.5 x the largest upland area
    nearby (main stem) OR carries >= q_keep m3/s itself (a real tributary). The nearest eligible
    segment wins. So a point next to a tiny side stream moves to the main river (Forsmo type), but a
    plant on a sizeable tributary near a confluence stays on its tributary. Both cases are flagged.
    Tier 2 (Filip, 2026-12-04): if tier 1 finds nothing, or only a stream below q_keep, the nearest
    river >= q_keep within far_m wins, flagged "far snap". JRC points are powerhouses, often
    underground with long tailrace tunnels (Stornorrfors: 1.7 km), and HydroRIVERS lines are coarse.
    far_m=0 switches tier 2 off. Returns None if nothing is found.
    """
    idx = list(sindex.query(p.buffer(max(snap_m, far_m))))
    if not idx:
        return None
    allc = rivers.iloc[idx].copy()
    allc["d"] = allc.distance(p)
    cand = allc[allc.d <= snap_m]
    far = allc[(allc.d <= far_m) & (allc.DIS_AV_CMS >= q_keep)]
    flags = []
    if cand.empty or cand.DIS_AV_CMS.max() < q_keep:
        if far.empty:
            if cand.empty:
                return None
        else:
            seg = far.loc[far.d.idxmin()]
            near = (f"; nearest line within {snap_m} m carries only {cand.DIS_AV_CMS.max():.1f} m3/s"
                    if len(cand) else f"; no line within {snap_m} m")
            flags.append(f"far snap: river {seg.DIS_AV_CMS:.0f} m3/s is {seg.d:.0f} m from the JRC point{near}; "
                         f"check tailrace")
            sp = seg.geometry.interpolate(seg.geometry.project(p))
            return _snap_result(seg, sp, flags)
    umax = cand.UPLAND_SKM.max()
    elig = cand[(cand.UPLAND_SKM >= 0.5 * umax) | (cand.DIS_AV_CMS >= q_keep)]
    seg = elig.loc[elig.d.idxmin()]
    nearest = cand.loc[cand.d.idxmin()]
    if int(nearest.HYRIV_ID) != int(seg.HYRIV_ID):
        flags.append(f"snap moved past a nearer small stream ({nearest.DIS_AV_CMS:.1f} m3/s at {nearest.d:.0f} m) "
                     f"to {seg.DIS_AV_CMS:.0f} m3/s at {seg.d:.0f} m")
    if seg.UPLAND_SKM < 0.5 * umax:
        big = cand.loc[cand.UPLAND_SKM.idxmax()]
        flags.append(f"near confluence: kept on own river ({seg.DIS_AV_CMS:.0f} m3/s) although a "
                     f"{big.DIS_AV_CMS:.0f} m3/s river is {big.d:.0f} m away")
    sp = seg.geometry.interpolate(seg.geometry.project(p))
    return _snap_result(seg, sp, flags)


def _snap_result(seg, sp, flags):
    return {"hyriv_id": int(seg.HYRIV_ID), "next_down": int(seg.NEXT_DOWN), "snap_dist_m": round(float(seg.d)),
            "upland_km2": float(seg.UPLAND_SKM), "Q_mean_hr": float(seg.DIS_AV_CMS),
            "snap_x": float(sp.x), "snap_y": float(sp.y), "main_riv": int(seg.MAIN_RIV), "dist_dn_km": float(seg.DIST_DN_KM),
            "snap_tier": 2 if any(f.startswith("far snap") for f in flags) else 1, "snap_flags": "; ".join(flags)}


def to_lonlat(x, y, crs=CRS_EU):
    from pyproj import Transformer
    return Transformer.from_crs(crs, 4326, always_xy=True).transform(x, y)


def utm_crs(lat, lon):
    """Local UTM zone (WGS 84) for metric work along a reach; same answer as GeoSeries.estimate_utm_crs()."""
    from pyproj import CRS
    from pyproj.aoi import AreaOfInterest
    from pyproj.database import query_utm_crs_info
    info = query_utm_crs_info(datum_name="WGS 84", area_of_interest=AreaOfInterest(lon, lat, lon, lat))
    return CRS.from_epsg(info[0].code)


def regulated_low_flow(plant_type, downstream_control_type=None):
    """(flag, reason). True for JRC type HDAM (storage dam) or a reach whose downstream_control is
    'reservoir': there the low-water depth is set by the reservoir level, not by Q95, so stage C must not
    use Q95 for the depth test at these sites (Filip, 2026-12-04)."""
    why = []
    if plant_type == "HDAM":
        why.append("JRC type HDAM (storage dam)")
    if downstream_control_type == "reservoir":
        why.append("downstream_control is reservoir")
    return bool(why), "; ".join(why)


def h_implied(annual_gwh, q_mean):
    if annual_gwh is None or pd.isna(annual_gwh) or not q_mean or q_mean <= 0:
        return None
    return annual_gwh * 1e9 / 8760 / (RHO * G * ETA * q_mean)


# ---------------------------------------------------------------- polite HTTP

def cache_key(url, params):
    s = url + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params or {}))
    return hashlib.sha1(s.encode()).hexdigest()


def http_json(session, url, params=None, subdir="http", retries=5, pause=1.0, timeout=120, valid=None, cache_url=None):
    """GET with an on-disk cache. Returns (data, meta). meta has 'cached' and, if live, rate-limit headers.
    valid(data) -> error string or None; an invalid response is retried and never cached.
    cache_url: key the cache on this instead of url (mirrors of one service share a cache)."""
    cf = CACHE / subdir / f"{cache_key(cache_url or url, params)}.json"
    if cf.exists():
        return json.loads(cf.read_text()), {"cached": True}
    last = None
    for attempt in range(retries):
        try:
            r = session.get(url, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT})
        except Exception as e:          # network hiccup: back off and retry
            last = str(e); time.sleep(5 * 2 ** attempt); continue
        if r.status_code == 429 or r.status_code >= 500:
            last = f"HTTP {r.status_code}: {r.text[:200]}"
            time.sleep(max(float(r.headers.get("Retry-After", 0) or 0), 10 * 2 ** attempt)); continue
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code} for {r.url}: {r.text[:300]}")
        try:
            data = r.json()
        except ValueError:      # HTML/XML error page with status 200 (seen on Overpass mirrors): retry, never cache
            import re
            last = "non-JSON reply: " + re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", r.text))[:200]
            time.sleep(5 * 2 ** attempt); continue
        bad = valid(data) if valid else None
        if bad:
            last = bad; time.sleep(10 * 2 ** attempt); continue
        cf.parent.mkdir(parents=True, exist_ok=True)
        cf.write_text(json.dumps(data))
        time.sleep(pause)
        meta = {"cached": False}
        for h in ("X-RateLimit-Cost", "X-RateLimit-Remaining", "X-RateLimit-Limit", "X-RateLimit-Window"):
            if h in r.headers:
                meta[h] = float(r.headers[h])
        return data, meta
    raise RuntimeError(f"gave up after {retries} tries: {last}")


# ---------------------------------------------------------------- the funnel guard

class NotACandidate(Exception):
    pass


def load_candidates(ids=None, path=None):
    """Stage B reads sites only through here. Any id not in candidates.csv is refused."""
    path = pathlib.Path(path or CANDIDATES_CSV)
    if not path.exists():
        raise FileNotFoundError(f"{path} not found; run 06_stage_a_candidates.py first")
    c = pd.read_csv(path)
    if ids:
        bad = [i for i in ids if i not in set(c.id)]
        if bad:
            raise NotACandidate(f"not stage-A candidates: {bad}. Add them with "
                                f"06_stage_a_candidates.py --include-ids if you really want them")
        c = c[c.id.isin(ids)]
    return c


# ---------------------------------------------------------------- never overwrite hand-entered values

def is_auto(source):
    return isinstance(source, str) and source.startswith(AUTO_TAG)


def protect_site_json(prev, new):
    """Hand-entered (kept): outlet with verified=true; non-null plant.head_m whose head_source is not auto;
    downstream_control with type != unknown whose source is not auto. Keys only in prev are kept too."""
    out = copy.deepcopy(new)
    for k, v in prev.items():
        out.setdefault(k, copy.deepcopy(v))
    if prev.get("outlet", {}).get("verified"):
        out["outlet"] = copy.deepcopy(prev["outlet"])
    pp = prev.get("plant", {})
    if pp.get("head_m") is not None and not is_auto(pp.get("head_source")):
        out.setdefault("plant", {})
        out["plant"]["head_m"], out["plant"]["head_source"] = pp["head_m"], pp.get("head_source")
    dc = prev.get("downstream_control", {})
    if dc.get("type", "unknown") != "unknown" and not is_auto(dc.get("source")):
        out["downstream_control"] = copy.deepcopy(dc)
    return out


def protect_priors(prev, new):
    """A prior entry is kept if its source is not auto (hand-entered, measured, agent-found)."""
    out = copy.deepcopy(new)
    for k, v in prev.items():
        if k not in out or not is_auto(v.get("source") if isinstance(v, dict) else None):
            out[k] = copy.deepcopy(v)
    return out


def reach_is_hand_made(path):
    """True if reach.csv exists and has any width with a non-auto source (then it is never overwritten)."""
    path = pathlib.Path(path)
    if not path.exists():
        return False
    r = pd.read_csv(path)
    has = r.width_m.notna() if "width_m" in r else pd.Series(False, index=r.index)
    src = r.source if "source" in r else pd.Series(None, index=r.index)
    return bool((has & ~src.apply(is_auto)).any())


# ---------------------------------------------------------------- selftest

def synthetic_rivers():
    """Main river along y=0 (20,000 km2, 450 m3/s), a tiny side stream at y=60 (300 km2, 5 m3/s),
    and a real tributary at x=5000 coming from the north (3,000 km2, 60 m3/s). Units: metres."""
    import geopandas as gpd
    from shapely.geometry import LineString
    return gpd.GeoDataFrame(
        {"HYRIV_ID": [1, 2, 3], "NEXT_DOWN": [0, 1, 1], "MAIN_RIV": [1, 1, 1], "DIST_DN_KM": [0.0, 10.0, 5.0],
         "UPLAND_SKM": [20000.0, 300.0, 3000.0],
         "DIS_AV_CMS": [450.0, 5.0, 60.0], "LENGTH_KM": [10.0, 1.0, 5.0]},
        geometry=[LineString([(0, 0), (10000, 0)]), LineString([(0, 60), (2000, 60)]),
                  LineString([(5000, 5000), (5000, 10)])], crs=CRS_EU)


def selftest():
    import tempfile
    from shapely.geometry import Point
    rv = synthetic_rivers(); si = rv.sindex
    # Forsmo type: point right on a tiny side stream, main river 250 m away -> main river, flagged
    s = snap_point(Point(1000, 250 - 190), rv, si)
    assert s["hyriv_id"] == 1 and "moved past" in s["snap_flags"], s
    # Tributary near a confluence: point 40 m from the tributary, 300 m from the main river -> stays
    s = snap_point(Point(5040, 300), rv, si)
    assert s["hyriv_id"] == 3 and "near confluence" in s["snap_flags"], s
    # On the main stem: no flags
    s = snap_point(Point(8000, 20), rv, si)
    assert s["hyriv_id"] == 1 and s["snap_flags"] == "" and s["snap_dist_m"] == 20, s
    # Nothing within 2 km -> None; tier 2 off -> None at 1.2 km
    assert snap_point(Point(8000, 3000), rv, si) is None
    assert snap_point(Point(8000, 1200), rv, si, far_m=0) is None
    # Tier 2: underground powerhouse 1.2 km from the main river -> far snap, flagged
    s = snap_point(Point(8000, 1200), rv, si)
    assert s["hyriv_id"] == 1 and s["snap_tier"] == 2 and s["snap_flags"].startswith("far snap"), s
    # Tier 2: only the tiny side stream within 500 m (5 m3/s at 0 m), main river 700 m away -> main, flagged
    from shapely.affinity import translate
    rv2 = rv.copy(); rv2.loc[1, "geometry"] = translate(rv2.geometry[1], 0, 540)        # side stream at y=600
    s = snap_point(Point(1000, 650), rv2, rv2.sindex)
    assert s["hyriv_id"] == 1 and s["snap_tier"] == 2 and "only 5.0 m3/s" in s["snap_flags"], s
    # Exceedance convention
    st = flow_stats(pd.Series(range(1, 366), dtype=float))
    assert st["Q95_exceeded"] < st["Q50"] < st["Q05_exceeded"]
    # UTM zone: Forsmo 33N, Lisbon 29N, Bucharest 35N
    assert utm_crs(63.27, 17.20).to_epsg() == 32633 and utm_crs(38.7, -9.1).to_epsg() == 32629 \
        and utm_crs(44.4, 26.1).to_epsg() == 32635
    # Implied head round trip
    assert abs(h_implied(RHO * G * ETA * 200 * 30 * 8760 / 1e9, 200) - 30) < 1e-9 and h_implied(None, 10) is None
    # regulated low flow
    assert regulated_low_flow("HDAM") == (True, "JRC type HDAM (storage dam)")
    assert regulated_low_flow("HROR", "reservoir")[0] and not regulated_low_flow("HROR", "free")[0]
    # Cache key is order-independent
    assert cache_key("u", {"a": 1, "b": 2}) == cache_key("u", {"b": 2, "a": 1})
    # Hand-entered values are never overwritten
    prev = {"outlet": {"lat": 1, "lon": 2, "verified": True, "source": "imagery 2025"},
            "plant": {"head_m": 31.0, "head_source": "operator page"},
            "downstream_control": {"type": "reservoir", "level_m": 50, "source": "vattendom"},
            "shype": {"subid_override": 14467}}
    new = {"outlet": {"lat": 9, "lon": 9, "verified": False, "source": AUTO_TAG + "snapped"},
           "plant": {"head_m": 12.0, "head_source": AUTO_TAG + "DEM"},
           "downstream_control": {"type": "free", "level_m": None, "source": AUTO_TAG + "no plant downstream"}}
    m = protect_site_json(prev, new)
    assert m["outlet"]["lat"] == 1 and m["plant"]["head_m"] == 31.0 and m["downstream_control"]["type"] == "reservoir" \
        and m["shype"]["subid_override"] == 14467
    prev_auto = {"plant": {"head_m": 10.0, "head_source": AUTO_TAG + "DEM"}}
    assert protect_site_json(prev_auto, new)["plant"]["head_m"] == 12.0       # auto values may be refreshed
    pr = protect_priors({"d_mean_m": {"kind": "measured", "source": "echo sounding 2026"},
                         "Q50_m3s": {"kind": "model", "source": AUTO_TAG + "old"}},
                        {"d_mean_m": {"kind": "assumption", "source": AUTO_TAG + "x"},
                         "Q50_m3s": {"kind": "model", "source": AUTO_TAG + "new"}})
    assert pr["d_mean_m"]["kind"] == "measured" and pr["Q50_m3s"]["source"] == AUTO_TAG + "new"
    with tempfile.TemporaryDirectory() as td:
        f = pathlib.Path(td) / "reach.csv"
        pd.DataFrame({"s_m": [0, 200], "width_m": [None, None], "width_sd_m": [None, None],
                      "source": [None, None]}).to_csv(f, index=False)
        assert not reach_is_hand_made(f)                                       # empty template may be filled
        pd.DataFrame({"s_m": [0, 200], "width_m": [80, None], "width_sd_m": [4, None],
                      "source": ["Lantmäteriet ortofoto 2024", None]}).to_csv(f, index=False)
        assert reach_is_hand_made(f)
        # funnel guard
        c = pathlib.Path(td) / "candidates.csv"
        pd.DataFrame({"id": ["H1", "H2"], "country": ["SE", "SE"]}).to_csv(c, index=False)
        assert list(load_candidates(["H2"], path=c).id) == ["H2"]
        try:
            load_candidates(["H2", "H999"], path=c); raise AssertionError("non-candidate accepted")
        except NotACandidate:
            pass
    print("hydro_common selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--check-fields" in sys.argv:
        f, miss = check_hydrorivers_fields()
        print("HydroRIVERS fields:", f); print("missing:", miss or "none")
    else:
        print(__doc__)
