"""Step 19: which turbine specification would fit each site? (exploration, not the SeaPattern class)

The class in result.json always uses SeaPattern's criteria (zone 10 m x 20 m, depth >= 5 m at low water,
velocity > 1.3 m/s at median flow). This script keeps the hydraulics and the uncertainty of each site exactly as
they are and only changes the turbine requirement, to show which sites a shallower or slower turbine could use,
and where along the 1 km reach the zone lies. It writes no evidence and does not change any class.

    python 19_turbine_envelope.py [--draws 20000]   ->  sites/turbine_envelope.csv

Variants (depth at low water, velocity at median flow): SeaPattern 5.0 m / 1.3 m/s, then 4.0/1.3, 3.0/1.3,
5.0/1.0, 4.0/1.0, 3.0/1.0. The relaxed ones are illustrations of other device classes, not requirements anyone
has given us.
"""
import argparse
import csv
import os

import numpy as np

from hk import contract as c
from hk import montecarlo as mc

HERE = os.path.dirname(os.path.abspath(__file__))
VARIANTS = [(5.0, 1.3), (4.0, 1.3), (3.0, 1.3), (5.0, 1.0), (4.0, 1.0), (3.0, 1.0)]


def site_inputs(sdir):
    site = c.read_json(os.path.join(sdir, "site.json"))
    rs, rw, rsd = c.read_reach(os.path.join(sdir, "reach.csv"))
    priors, _ = mc.resolve_priors(c.read_json(os.path.join(sdir, "priors.json")), site, rs, rw, rsd)
    return priors, rs, rw


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--draws", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=11)
    a = ap.parse_args()
    sites = os.path.join(HERE, "sites")
    rows = list(csv.DictReader(open(os.path.join(sites, "summary.csv"), encoding="utf-8")))
    out = []
    head = "site    " + "".join(f"{d:.0f}m/{v:.1f}  " for d, v in VARIANTS) + " zone start (median, m)"
    print(head)
    for r in sorted(rows, key=lambda x: -float(x["p_suitable"])):
        priors, rs, rw = site_inputs(os.path.join(sites, r["site"]))
        row = {"site": r["site"], "name": r["name"], "seapattern_class": r["class"]}
        starts = []
        for d, v in VARIANTS:
            _, o = mc.run(priors, rs, rw, n_draws=a.draws, seed=a.seed,
                          config={"depth_min_m": d, "velocity_min_ms": v})
            p = float(np.mean(o["zone_ok"]))
            row[f"p_{d:.0f}m_{v:.1f}ms"] = round(p, 4)
            row[f"class_{d:.0f}m_{v:.1f}ms"] = c.classify(p)
            z = o["zone_nearest_start_m"][o["zone_ok"]]
            starts.append(float(np.median(z)) if z.size else float("nan"))
        row["zone_start_median_m_relaxed_3m_1.0ms"] = None if np.isnan(starts[-1]) else round(starts[-1])
        out.append(row)
        print(f"{r['site']:7s} " + "".join(f"{row[f'p_{d:.0f}m_{v:.1f}ms']:.2f}     " for d, v in VARIANTS)
              + ("-" if np.isnan(starts[-1]) else f"{starts[-1]:.0f}"))
    path = os.path.join(sites, "turbine_envelope.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    for d, v in VARIANTS:
        k = f"class_{d:.0f}m_{v:.1f}ms"
        n_s = sum(o[k] == "suitable" for o in out)
        n_u = sum(o[k] == "uncertain" for o in out)
        print(f"depth {d:.0f} m, velocity {v:.1f} m/s: {n_s} suitable, {n_u} uncertain, {len(out) - n_s - n_u} unsuitable")
    print(f"-> {os.path.relpath(path, HERE)}")


if __name__ == "__main__":
    main()
