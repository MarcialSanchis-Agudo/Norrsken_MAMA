"""Provisional inputs for a real site, so Blocks 3 to 5 can run before its geometry is measured.

    python3 tools/provisional_site.py --site H716

Uses what exists: the daily discharge in sites/<id>/discharge.csv (S-HYPE, a model). Everything else is an
assumption and is labelled so: width, depth, bed slope, downstream control. It never overwrites reach.csv or
priors.json. When real files arrive (reach_from_osm.py, 03_bridge.py), the ledger sees the inputs change, reopens
the results and reruns them.
"""
import argparse
import csv
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from hk import contract as c

BY = "block3.provisional_site"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--root", default=ROOT)
    a = ap.parse_args()
    d = c.site_dir(a.root, a.site)
    site = c.read_json(os.path.join(d, "site.json"))
    with open(os.path.join(d, "discharge.csv"), newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    q = np.array([float(r["Q_m3s"]) for r in rows if r["Q_m3s"] not in ("", "nan")])
    q = q[np.isfinite(q)]
    q50, q95 = float(np.quantile(q, 0.5)), float(np.quantile(q, 0.05))     # Q95 = exceeded 95 % of the time
    flow_src = f"discharge.csv: {len(q)} daily values {rows[0]['time']} to {rows[-1]['time']}; {rows[0]['source']}"
    wrote = []

    reach_path = os.path.join(d, "reach.csv")
    if not os.path.exists(reach_path):
        w = round(4.8 * q50 ** 0.5)          # regime-width rule of thumb (Lacey), from memory, unverified
        src = "ASSUMPTION, no width observed: regime-width rule 4.8 sqrt(Q50); replace with reach_from_osm.py"
        with open(reach_path, "w", newline="", encoding="utf-8") as f:
            wr = csv.writer(f)
            wr.writerow(["s_m", "width_m", "width_sd_m", "source"])
            for s in (0, 200, 400, 600, 800, 1000):
                wr.writerow([s, w, round(0.35 * w), src])
        wrote.append(("input.reach", f"reach.csv: constant {w} m, sd 35 %", "assumption", src))

    pri_path = os.path.join(d, "priors.json")
    if not os.path.exists(pri_path):
        A = lambda spec, why: dict(spec, kind="assumption", source="ASSUMPTION, tools/provisional_site.py: " + why)
        M = lambda spec, why: dict(spec, kind="model", source=why)
        ratio = q95 / q50
        priors = {
            "Q50_m3s": M({"dist": "lognormal", "median": round(q50, 1), "gsd": 1.10}, flow_src + "; 10 % spread assumed for model error"),
            "q95_ratio": M({"dist": "normal", "mean": round(ratio, 3), "sd": round(0.1 * ratio, 3), "low": round(0.5 * ratio, 3),
                            "high": min(1.0, round(1.5 * ratio, 3))}, flow_src + "; 10 % spread assumed"),
            "d_mean_m": A({"dist": "lognormal", "median": 6.0, "gsd": 1.5}, "no depth data; wide prior"),
            "bed_slope": A({"dist": "lognormal", "median": 2.0e-4, "gsd": 2.0}, "no slope data; wide prior"),
            "pool_drop_low_m": A({"dist": "uniform", "low": 0.0, "high": 1.0}, "no level record"),
        }
        c.write_json(pri_path, priors)
        wrote.append(("input.flow_regime", {"Q50_m3s": round(q50, 1), "Q95_m3s": round(q95, 1), "resolution": "daily"}, "model", flow_src))
        wrote.append(("input.priors", "priors.json: flow from S-HYPE; depth, slope and pool level assumed", "assumption",
                      "tools/provisional_site.py"))

    have = {e["need"] for e in c.read_evidence(d)}
    if "input.site" not in have:
        ctl = (site.get("downstream_control") or {}).get("type", "unknown")
        wrote.insert(0, ("input.site", {"outlet_verified": bool(site.get("outlet", {}).get("verified")), "downstream_control": ctl},
                         "assumption", "site.json from 01_sites.py; outlet is the plant point, not a located tailrace"))
    for need, value, kind, src in wrote:
        c.append_evidence(d, need, value, kind, src, BY)
    print(f"{a.site}: Q50 {q50:.0f}, Q95 {q95:.0f} m3/s; wrote " + (", ".join(w[0] for w in wrote) or "nothing (inputs already present)"))


if __name__ == "__main__":
    main()
