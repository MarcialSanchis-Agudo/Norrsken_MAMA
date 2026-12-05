"""How much does each site's class depend on the low-water assumption?

Block 1 flags regulated sites (JRC type HDAM, or a reservoir downstream): there the low-water level is set by
operation, not by the modelled Q95. Block 3 uses Q95 and the low pool level for the depth test, so this script
reruns every site in sites/summary.csv with the most favourable low-water state (low-water flow = median flow,
no pool drawdown). A site that is unsuitable in both runs is unsuitable whatever the low-water level is.

    python 17_low_water_sensitivity.py [--draws 20000]     ->  sites/low_water_sensitivity.csv

This is a sensitivity run, not a result: it writes no evidence and does not change result.json.
"""
import argparse
import csv
import os

import numpy as np

from hk import contract as c
from hk import montecarlo as mc

HERE = os.path.dirname(os.path.abspath(__file__))
FIXED = {"kind": "assumption", "source": "17_low_water_sensitivity.py: most favourable low-water state"}


def favourable_p(site_dir, draws, seed):
    site = c.read_json(os.path.join(site_dir, "site.json"))
    rs, rw, rsd = c.read_reach(os.path.join(site_dir, "reach.csv"))
    pri = c.read_json(os.path.join(site_dir, "priors.json"))
    pri.pop("Q95_m3s", None)
    pri["q95_ratio"] = dict(FIXED, dist="fixed", value=1.0)
    pri["pool_drop_low_m"] = dict(FIXED, dist="fixed", value=0.0)
    priors, _ = mc.resolve_priors(pri, site, rs, rw, rsd)
    _, out = mc.run(priors, rs, rw, n_draws=draws, seed=seed)
    return float(np.mean(out["zone_ok"])), float(np.mean(out["depth_ok"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--draws", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    sites = os.path.join(HERE, "sites")
    rows = list(csv.DictReader(open(os.path.join(sites, "summary.csv"), encoding="utf-8")))
    out = []
    for r in sorted(rows, key=lambda x: -float(x["p_suitable"])):
        p, p_depth = favourable_p(os.path.join(sites, r["site"]), a.draws, a.seed)
        cls = c.classify(p)
        out.append({"site": r["site"], "name": r["name"], "class": r["class"], "p_suitable": r["p_suitable"],
                    "class_favourable_low_water": cls, "p_favourable_low_water": round(p, 4),
                    "p_depth_favourable_low_water": round(p_depth, 4),
                    "class_depends_on_low_water": cls != r["class"]})
        print(f"{r['site']:7s}{r['class']:11s}p {float(r['p_suitable']):.3f}  ->  {cls:11s}p {p:.3f}"
              f"{'   CLASS CHANGES' if cls != r['class'] else ''}")
    path = os.path.join(sites, "low_water_sensitivity.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    n = sum(o["class_depends_on_low_water"] for o in out)
    both = sum(o["class"] == "unsuitable" and not o["class_depends_on_low_water"] for o in out)
    print(f"{len(out)} sites: {both} unsuitable in both runs, {n} change class -> {os.path.relpath(path, HERE)}")


if __name__ == "__main__":
    main()
