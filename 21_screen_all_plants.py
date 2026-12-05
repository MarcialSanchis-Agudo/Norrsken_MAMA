"""Step 21: screen EVERY plant of Block 1's stage A table with the twin (no stage B data needed).

Stage A (06_stage_a_candidates.py) snaps every JRC plant of the chosen countries to HydroRIVERS and keeps only
the top 40 per country for the expensive stage B (flow series, OSM widths, DEM). This step runs the same twin and
the same SeaPattern criteria on all the other plants too, from stage A's own columns, with wide screening priors
(all marked assumption):
- Q50: lognormal, median 0.85 x HydroRIVERS mean discharge (Q_mean_hr), factor 1.3
- q95_ratio: uniform 0.2 to 0.7; depth: lognormal median 5 m, factor 2
- width and slope: the six SWORD river nodes downstream of the node nearest the snapped point when cached
  (cache/sword/sword_nodes_<CC>.parquet, within 1 km): their widths and water-surface slope (factor 2.5);
  else stage A's hydraulic-geometry width W_est = 4 Q^0.5 and slope 2e-4 (factor 3).
  Width uncertainty factor 1.25 (SWORD) or 1.6 (W_est)
- downstream control: reservoir with probability 0.7 if Block 1 flags regulated_low_flow, else 0.5
Plants with no river (drop_reason "no river found") are listed as not screened.

    python 06_stage_a_candidates.py --countries ALL --min-mw 10      # Block 1, once (downloads HydroRIVERS Europe)
    python 21_screen_all_plants.py [--draws 2000] [--jobs 4]         ->  sites/screen_all_plants.csv

Screening only. A plant ranked high here is a candidate for stage B and Blocks 3 to 5, not a finding.
Check against the detailed runs (Sweden, 30 plants, 2026-12-05): screening agrees on 22 of 23 unsuitable, but
classes only 3 of the 7 detailed "uncertain" plants as uncertain (Krångede: 0.61 detailed, 0.06 screened). So a
plant that screens unsuitable is NOT excluded: the screen is a ranking aid, and stage B is needed for a class.
"""
import argparse
import math
import multiprocessing as mp
import os

import numpy as np
import pandas as pd

from hk import contract as c
from hk import montecarlo as mc

HERE = os.path.dirname(os.path.abspath(__file__))
STATIONS = np.arange(0.0, 1001.0, 200.0)
A = "assumption"


def sword_reach(row, sword):
    """Widths and water-surface slope of the six SWORD river nodes from the one nearest the snapped point
    downstream (node ids grow upstream). None if no river node within 1 km."""
    if sword is None or not np.isfinite(row.get("snap_lat", np.nan)):
        return None, None
    d = np.hypot((sword.y.to_numpy() - row["snap_lat"]) * 111.2e3,
                 (sword.x.to_numpy() - row["snap_lon"]) * 111.2e3 * math.cos(math.radians(row["snap_lat"])))
    k = int(np.argmin(d))
    if d[k] > 1000:
        return None, None
    nid, rid = sword.node_id.iloc[k], sword.reach_id.iloc[k]
    g = sword[(sword.reach_id == rid) & (sword.node_id <= nid)].sort_values("node_id", ascending=False).head(6)
    widths = g.width.to_numpy(float)
    if len(widths) < 6:
        widths = np.pad(widths, (0, 6 - len(widths)), mode="edge")
    z = g.wse.to_numpy(float)
    slope = None
    if len(z) >= 4 and np.all(z > 0) and np.ptp(z) < 50:
        s = float(-np.polyfit(np.arange(len(z)) * 200.0, z, 1)[0])
        slope = s if s > 0 else None
    return widths, slope


def evaluate(args):
    row, widths, wsrc, slope, draws, seed = args
    q = float(row["Q_mean_hr"])
    gsd = 1.25 if wsrc == "SWORD" else 1.6
    widths = np.asarray(widths, float)
    priors = {
        "Q50_m3s": {"dist": "lognormal", "median": 0.85 * q, "gsd": 1.3, "kind": A, "source": "HydroRIVERS x 0.85"},
        "q95_ratio": {"dist": "uniform", "low": 0.2, "high": 0.7, "kind": A, "source": "screening"},
        "d_mean_m": {"dist": "lognormal", "median": 5.0, "gsd": 2.0, "kind": A, "source": "no depth data"},
        "bed_slope": ({"dist": "lognormal", "median": float(np.clip(slope, 1e-5, 1e-2)), "gsd": 2.5, "kind": A,
                       "source": "SWORD water-surface slope"} if slope else
                      {"dist": "lognormal", "median": 2e-4, "gsd": 3.0, "kind": A, "source": "default"}),
        "w_scale": {"dist": "lognormal", "median": 1.0, "gsd": gsd, "kind": A, "source": f"width from {wsrc}"},
        "reservoir_control": {"dist": "bernoulli", "p": 0.7 if bool(row.get("regulated_low_flow")) else 0.5,
                              "kind": A, "source": "screening"},
    }
    pri, _ = mc.resolve_priors(priors, {}, STATIONS, widths, 0.1 * widths)
    _, o = mc.run(pri, STATIONS, widths, n_draws=draws, seed=seed)
    return float(np.mean(o["zone_ok"])), float(np.mean(o["depth_ok"])), float(np.mean(o["velocity_ok"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage-a", default=os.path.join(HERE, "auto", "stage_a_all.csv"))
    ap.add_argument("--draws", type=int, default=2000)
    ap.add_argument("--jobs", type=int, default=max(1, os.cpu_count() or 1))
    ap.add_argument("--seed", type=int, default=5)
    a = ap.parse_args()
    df = pd.read_csv(a.stage_a)
    ok = df.Q_mean_hr.notna() & (df.Q_mean_hr > 0) & df.snap_lat.notna()
    jobs, meta = [], []
    swords = {}
    for _, r in df[ok].iterrows():
        cc = r["country_code"]
        if cc not in swords:
            p = os.path.join(HERE, "cache", "sword", f"sword_nodes_{cc}.parquet")
            swords[cc] = (pd.read_parquet(p, columns=["node_id", "reach_id", "x", "y", "width", "wse", "lakeflag"])
                          .query("lakeflag == 0 and width > 0") if os.path.exists(p) else None)
        widths, slope = sword_reach(r, swords[cc])
        src = "SWORD" if widths is not None else "W_est"
        if widths is None:
            widths = np.full(len(STATIONS), float(r["W_est_m"]))
        jobs.append((r.to_dict(), widths, src, slope, a.draws, a.seed))
        meta.append((r, float(np.median(widths)), src))
    print(f"{len(df)} plants in stage A, {len(jobs)} on a river with discharge: screening them all")
    with mp.Pool(a.jobs) as pool:
        res = pool.map(evaluate, jobs, chunksize=4)
    rows = []
    for (r, w, src), (p, pdp, pv) in zip(meta, res):
        rows.append({"id": r["id"], "name": r["name"], "country": r["country_code"], "MW": r["installed_capacity_MW"],
                     "type": r["type"], "lat": r["lat"], "lon": r["lon"], "Q_mean_m3s": round(float(r["Q_mean_hr"]), 1),
                     "width_m": round(w, 1), "width_source": src, "q_mean_m2s": round(float(r["Q_mean_hr"]) / w, 2),
                     "p_suitable": round(p, 4), "p_depth": round(pdp, 4), "p_velocity": round(pv, 4),
                     "class": c.classify(p), "stage_b_candidate": bool(r.get("is_candidate")),
                     "regulated_low_flow": bool(r.get("regulated_low_flow"))})
    for _, r in df[~ok].iterrows():
        rows.append({"id": r["id"], "name": r["name"], "country": r["country_code"], "MW": r["installed_capacity_MW"],
                     "type": r["type"], "lat": r["lat"], "lon": r["lon"], "class": "not screened",
                     "stage_b_candidate": bool(r.get("is_candidate")), "note": r.get("drop_reason")})
    out = pd.DataFrame(rows).sort_values("p_suitable", ascending=False, na_position="last")
    out["rank_in_country"] = out.groupby("country").p_suitable.rank(ascending=False, method="first")
    path = os.path.join(HERE, "sites", "screen_all_plants.csv")
    out.to_csv(path, index=False)
    s = out[out["class"] != "not screened"]
    print(s.groupby("country")["class"].value_counts().unstack(fill_value=0).to_string())
    new = s[(~s.stage_b_candidate) & (s["class"] != "unsuitable")]
    print(f"\nplants outside the stage B top 40 that screen uncertain or better: {len(new)}")
    if len(new):
        print(new.head(20)[["id", "name", "country", "MW", "Q_mean_m3s", "width_m", "width_source", "p_suitable"]].to_string(index=False))
    print(f"-> {os.path.relpath(path, HERE)}")


if __name__ == "__main__":
    main()
