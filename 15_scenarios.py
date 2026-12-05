"""Try the open conditions: recompute the class for one site under alternative boundary conditions and
model options, on the same Monte Carlo draws.

    python3 15_scenarios.py --site H716 [--draws 50000]

Writes sites/<id>/scenarios.json and appends evidence (need: scenarios). The base case repeats 12_hydraulic_twin.py's
settings. A scenario changes one thing; add a row to SCENARIOS to try another.
"""
import argparse
import datetime as dt
import math
import os

from hk import contract as c
from hk import montecarlo as mc

BY = "block3.scenarios"
FIX = lambda v: {"dist": "fixed", "value": v}

# id, what changes, config overrides, prior overrides
SCENARIOS = [
    ("base", "settings of result.json", {}, {}),
    ("pool_control", "downstream level set by a pool", {}, {"reservoir_control": FIX(1.0)}),
    ("free_outfall", "free outfall: friction sets the depth", {}, {"reservoir_control": FIX(0.0)}),
    ("low_conveyance", "conveyance 11 % lower, as with one hydraulic radius for the section (the form EPA SWMM uses)",
     {"n_factor": 1.12}, {}),
    ("beyond_100_m", "zones starting in the first 100 m ignored (the outlet jet is not modelled)", {"exclude_first_m": 100.0}, {}),
    ("beyond_300_m", "zones starting in the first 300 m ignored", {"exclude_first_m": 300.0}, {}),
    ("zone_20_across", "zone turned: 20 m across the stream, 10 m along", {"ds_m": 10.0, "zone_across_m": 20.0, "zone_along_m": 10.0}, {}),
]


def wilson(k, n, z=1.96):
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round(mid - half, 4), round(mid + half, 4)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--root", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--draws", type=int, default=50_000)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    d = c.site_dir(a.root, a.site)
    site = c.read_json(os.path.join(d, "site.json"))
    rs, rw, rsd = c.read_reach(os.path.join(d, "reach.csv"))
    base_priors, _ = mc.resolve_priors(c.read_json(os.path.join(d, "priors.json")), site, rs, rw, rsd)
    state = c.state_version(d)
    obs = c.observations(d)          # measurements on record: measured inputs are drawn from their posterior

    rows = []
    for sid, label, cfg, pri in SCENARIOS:
        _, out = mc.run({**base_priors, **pri}, rs, rw, n_draws=a.draws, seed=a.seed, config=cfg, obs=obs)
        k = int(out["suitable"].sum())
        p = round(k / a.draws, 4)
        rows.append({"id": sid, "label": label, "p_suitable": p, "ci95": wilson(k, a.draws), "class": c.classify(p),
                     "p_depth": round(float(out["depth_ok"].mean()), 4), "p_velocity": round(float(out["velocity_ok"].mean()), 4),
                     "config": cfg, "priors_fixed": {k2: v["value"] for k2, v in pri.items()}})
    ps = [r["p_suitable"] for r in rows]
    classes = sorted({r["class"] for r in rows})
    res = {"site_id": a.site, "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "state_version": state, "n_draws": a.draws, "seed": a.seed, "kind": "model",
           "p_suitable_range": [min(ps), max(ps)], "classes_seen": classes, "class_is_robust": len(classes) == 1,
           "scenarios": rows}
    c.write_json(os.path.join(d, "scenarios.json"), res)
    c.append_evidence(d, "scenarios", {"p_suitable_range": res["p_suitable_range"], "classes_seen": classes}, "model",
                      f"15_scenarios.py, {len(rows)} scenarios x {a.draws} draws, seed {a.seed}", BY, state)
    print(f"{a.site}: class under {len(rows)} sets of conditions: {', '.join(classes)}; p from {min(ps)} to {max(ps)}")
    for r in rows:
        print(f"  {r['id']:15s} p = {r['p_suitable']:.4f}  {r['class']:10s} {r['label']}")


if __name__ == "__main__":
    main()
