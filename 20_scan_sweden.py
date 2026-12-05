"""Step 20: screen every kilometre of large river in Sweden, below existing plants and elsewhere (new locations).

Inputs, both already cached by Block 1 (no network):
- SWORD v17c river nodes for Sweden (cache/sword/sword_nodes_SE.parquet): width and water-surface elevation about
  every 200 m on rivers wider than about 30 m. Lake nodes are left out.
- HydroRIVERS v1.0 for Sweden (cache/hydrorivers/hr_SE_3035.parquet): long-term mean discharge per segment. A window
  takes the largest HydroRIVERS discharge within 1 km of its middle node; near a confluence a tributary can get
  the main river's flow (screening error, check before use).

Every window of six consecutive river nodes (s = 0, 200, ..., 1000 m in the flow direction; SWORD node ids grow
upstream) is a candidate reach. A deterministic pre-filter drops windows that cannot pass even with generous
inputs (mean discharge below 20 m3/s, or mean discharge per unit width below 2 m2/s, while SeaPattern needs about
6.5 m2/s at median flow). The rest go through the same hydraulic twin and the same SeaPattern criteria as the
plant sites, with wide screening priors (all marked assumption):
- Q50: lognormal, median 0.85 x HydroRIVERS mean discharge, factor 1.3 (modelled mean; median/mean ratio assumed)
- q95_ratio: uniform 0.2 to 0.7; depth: lognormal median 5 m, factor 2 (no depth data anywhere)
- bed slope: from the SWORD water-surface elevations over the window (lognormal, factor 2.5), else 2e-4
- downstream control unknown: reservoir with probability 0.5
Each window is tagged with the nearest JRC plant within 2 km of its start ("below an existing plant") or as a
new location. Only the best window per SWORD reach is listed (overlapping windows describe the same place).

    python 20_scan_sweden.py [--draws 2000] [--jobs 2]   ->  sites/scan_SE.csv, sites/scan_SE.geojson

Screening only: fewer draws (Monte Carlo error about 0.01) and wider priors than the plant sites, no outlet,
no site visit. A window that comes out uncertain here is a place to look at, not a finding.
"""
import argparse
import csv
import json
import math
import multiprocessing as mp
import os

import numpy as np
import pandas as pd

from hk import contract as c
from hk import montecarlo as mc

HERE = os.path.dirname(os.path.abspath(__file__))
STATIONS = np.arange(0.0, 1001.0, 200.0)
Q_MIN, Q_PER_W_MIN = 20.0, 2.0
MATCH_M = 1000.0
A = "assumption"


def load_windows():
    from pyproj import Transformer
    from shapely import STRtree, from_wkb, Point
    nodes = pd.read_parquet(os.path.join(HERE, "cache/sword/sword_nodes_SE.parquet"))
    nodes = nodes[(nodes.lakeflag == 0) & (nodes.width > 0)].copy()
    hr = pd.read_parquet(os.path.join(HERE, "cache/hydrorivers/hr_SE_3035.parquet"))
    hr = hr[hr.DIS_AV_CMS >= 5].reset_index(drop=True)
    geoms = from_wkb(hr.geometry.to_numpy())
    tree = STRtree(geoms)
    to3035 = Transformer.from_crs(4326, 3035, always_xy=True)
    wins = []
    for rid, g in nodes.groupby("reach_id"):
        g = g.sort_values("node_id", ascending=False)          # ids grow upstream: descending = downstream
        if len(g) < 6:
            continue
        x, y, w, z = g.x.to_numpy(), g.y.to_numpy(), g.width.to_numpy(float), g.wse.to_numpy(float)
        name = str(g.river_name.iloc[0]) if "river_name" in g else ""
        for i in range(0, len(g) - 5, 2):
            sl = slice(i, i + 6)
            mx, my = to3035.transform(x[i + 3], y[i + 3])
            j = tree.query(Point(mx, my).buffer(MATCH_M))      # HydroRIVERS lines are coarse (median offset ~350 m):
            if len(j) == 0:                                   # take the largest river within MATCH_M
                continue
            q = float(hr.DIS_AV_CMS.iloc[j].max())
            ww = w[sl]
            if q < Q_MIN or q / np.median(ww) < Q_PER_W_MIN:
                continue
            zz = z[sl]
            ok = np.all(zz > 0) and np.ptp(zz) < 50
            slope = float(-np.polyfit(STATIONS, zz, 1)[0]) if ok else float("nan")
            wins.append({"reach_id": int(rid), "i": i, "river": name, "lon": float(x[i]), "lat": float(y[i]),
                         "lon_end": float(x[i + 5]), "lat_end": float(y[i + 5]), "Q_mean": q,
                         "widths": [float(v) for v in ww], "slope": slope,
                         "line": [[float(a), float(b)] for a, b in zip(x[sl], y[sl])]})
    return wins


def priors_for(win):
    s = win["slope"]
    slope = ({"dist": "lognormal", "median": float(np.clip(s, 1e-5, 1e-2)), "gsd": 2.5, "kind": "model",
              "source": "auto: SWORD water-surface elevations over the window"}
             if np.isfinite(s) and s > 0 else
             {"dist": "lognormal", "median": 2e-4, "gsd": 3.0, "kind": A, "source": "auto: no usable slope; default"})
    return {
        "Q50_m3s": {"dist": "lognormal", "median": 0.85 * win["Q_mean"], "gsd": 1.3, "kind": A,
                    "source": "auto: HydroRIVERS DIS_AV_CMS x 0.85 (screening)"},
        "q95_ratio": {"dist": "uniform", "low": 0.2, "high": 0.7, "kind": A, "source": "auto: screening range"},
        "d_mean_m": {"dist": "lognormal", "median": 5.0, "gsd": 2.0, "kind": A, "source": "auto: no depth data"},
        "bed_slope": slope,
        "reservoir_control": {"dist": "bernoulli", "p": 0.5, "kind": A, "source": "auto: control unknown"},
    }


def evaluate(args):
    win, draws, seed = args
    widths = np.array(win["widths"])
    sd = np.maximum(0.1 * widths, 5.0)
    site = {"downstream_control": {"type": "unknown"}}
    priors, _ = mc.resolve_priors(priors_for(win), site, STATIONS, widths, sd)
    _, o = mc.run(priors, STATIONS, widths, n_draws=draws, seed=seed)
    z = o["zone_ok"]
    starts = o["zone_nearest_start_m"][z]
    return {"p_suitable": float(np.mean(z)), "p_depth": float(np.mean(o["depth_ok"])),
            "p_velocity": float(np.mean(o["velocity_ok"])),
            "zone_start_median_m": float(np.median(starts)) if starts.size else None}


def nearest_plant(win, plants):
    lat0, lon0 = math.radians(win["lat"]), win["lon"]
    d = np.hypot((plants.lat.to_numpy() - win["lat"]) * 111.2e3,
                 (plants.lon.to_numpy() - lon0) * 111.2e3 * math.cos(lat0))
    k = int(np.argmin(d))
    return plants.iloc[k], float(d[k])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--draws", type=int, default=2000)
    ap.add_argument("--jobs", type=int, default=max(1, os.cpu_count() or 1))
    ap.add_argument("--seed", type=int, default=3)
    a = ap.parse_args()
    wins = load_windows()
    print(f"{len(wins)} one-kilometre windows pass the pre-filter (Q_mean >= {Q_MIN:g} m3/s, Q/W >= {Q_PER_W_MIN:g} m2/s)")
    with mp.Pool(a.jobs) as pool:
        res = pool.map(evaluate, [(w, a.draws, a.seed) for w in wins], chunksize=8)
    plants = pd.read_csv(os.path.join(HERE, "auto/stage_a_all.csv"))
    plants = plants[["id", "name", "lat", "lon", "installed_capacity_MW"]].dropna(subset=["lat", "lon"])
    rows = []
    for w, r in zip(wins, res):
        pl, d = nearest_plant(w, plants)
        where = f"below or at plant {pl['id']} ({d:.0f} m)" if d <= 2000 else "new location"
        rows.append({"reach_id": w["reach_id"], "window": w["i"], "river": w["river"],
                     "lat": round(w["lat"], 5), "lon": round(w["lon"], 5), "Q_mean_m3s": round(w["Q_mean"], 1),
                     "width_median_m": round(float(np.median(w["widths"])), 1),
                     "q_mean_m2s": round(w["Q_mean"] / float(np.median(w["widths"])), 2),
                     "slope": None if not np.isfinite(w["slope"]) else round(w["slope"], 6),
                     **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()},
                     "class": c.classify(r["p_suitable"]), "nearest_plant": pl["id"], "nearest_plant_name": pl["name"],
                     "nearest_plant_m": round(d), "location": "new" if d > 2000 else "existing plant",
                     "where": where, "_line": w["line"]})
    df = pd.DataFrame(rows).sort_values("p_suitable", ascending=False)
    best = df.drop_duplicates("reach_id").reset_index(drop=True)      # one window per SWORD reach
    out = os.path.join(HERE, "sites", "scan_SE.csv")
    best.drop(columns="_line").to_csv(out, index=False)
    feats = [{"type": "Feature", "geometry": {"type": "LineString", "coordinates": r["_line"]},
              "properties": {k: r[k] for k in ("reach_id", "river", "p_suitable", "class", "location", "where",
                                               "Q_mean_m3s", "width_median_m")}}
             for _, r in best.iterrows() if r["p_suitable"] > 0.2]
    json.dump({"type": "FeatureCollection", "features": feats}, open(out.replace(".csv", ".geojson"), "w"))
    for loc in ("new", "existing plant"):
        b = best[best.location == loc]
        print(f"{loc:15s}: {len(b)} reaches; suitable {(b['class'] == 'suitable').sum()}, "
              f"uncertain {(b['class'] == 'uncertain').sum()}, unsuitable {(b['class'] == 'unsuitable').sum()}")
    print("\nTop new locations:")
    print(best[best.location == "new"].head(15)[["river", "lat", "lon", "Q_mean_m3s", "width_median_m", "p_suitable",
                                                  "p_depth", "p_velocity", "nearest_plant_name", "nearest_plant_m"]].to_string(index=False))
    print(f"\n-> {os.path.relpath(out, HERE)} and scan_SE.geojson ({len(feats)} reaches with p > 0.2)")


if __name__ == "__main__":
    main()
