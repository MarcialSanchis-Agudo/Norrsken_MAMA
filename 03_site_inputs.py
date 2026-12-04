#!/usr/bin/env python3
"""Writes the block 1 handoff files that blocks 3-5 read, without overwriting anything typed by hand.

  sites/<id>/reach.csv    template: s_m = 0, 200, ..., 1000; width_m and width_sd_m left empty for hand measurement
  sites/<id>/priors.json  Q50_m3s and Q95_m3s from discharge.csv; d_mean_m and bed_slope as marked assumptions
                          unless a real value is already in the file (kind != "assumption" is never touched)

Usage: python 03_site_inputs.py --ids H716 H326 H385 H361 H737
       python 03_site_inputs.py --check      # lists what is still missing per site
NOTE: the exact priors.json schema must match block 3's reader. Adjust PRIOR_* below if it differs.
"""
import argparse, json, pathlib, sys
import pandas as pd

S_POINTS = [0, 200, 400, 600, 800, 1000]
PRIOR_D_MEAN = {"dist": "lognormal", "median": 5.0, "gsd": 2.0, "kind": "assumption",
                "source": "no depth data found; wide prior centred on the 5 m criterion"}
PRIOR_SLOPE = {"dist": "lognormal", "median": 2e-4, "gsd": 3.0, "kind": "assumption",
               "source": "handoff default; replace with water-surface drop from the national elevation model"}


def q_priors(dq):
    d = pd.read_csv(dq); q = d.Q_m3s; src = d.source.iloc[0] if "source" in d else str(dq)
    return ({"dist": "point", "value": round(float(q.quantile(0.5)), 2), "kind": "model", "source": src},
            {"dist": "point", "value": round(float(q.quantile(0.05)), 2), "kind": "model",
             "source": src + "; Q95 = flow exceeded 95% of days (5th percentile)"})


def write_site(sd):
    reach = sd / "reach.csv"
    if not reach.exists():
        pd.DataFrame({"s_m": S_POINTS, "width_m": None, "width_sd_m": None, "source": None}).to_csv(reach, index=False)
    pj = sd / "priors.json"
    pri = json.loads(pj.read_text()) if pj.exists() else {}
    dq = sd / "discharge.csv"
    if dq.exists():
        q50, q95 = q_priors(dq)
        for k, v in (("Q50_m3s", q50), ("Q95_m3s", q95)):
            if pri.get(k, {}).get("kind") in (None, "model"):
                pri[k] = v
    pri.setdefault("d_mean_m", PRIOR_D_MEAN)
    pri.setdefault("bed_slope", PRIOR_SLOPE)
    pj.write_text(json.dumps(pri, indent=1, ensure_ascii=False))


def check(sd):
    miss = []
    s = json.loads((sd / "site.json").read_text())
    if not s.get("outlet", {}).get("verified"): miss.append("outlet not verified")
    if s.get("plant", {}).get("head_m") is None: miss.append("head_m")
    if s.get("downstream_control", {}).get("type", "unknown") == "unknown": miss.append("downstream_control")
    if s.get("shype", {}).get("needs_map_check"): miss.append("subcatchment needs map check")
    r = sd / "reach.csv"
    if not r.exists() or pd.read_csv(r).width_m.isna().any(): miss.append("reach.csv widths")
    p = json.loads((sd / "priors.json").read_text()) if (sd / "priors.json").exists() else {}
    for k in ("Q50_m3s", "Q95_m3s", "d_mean_m", "bed_slope"):
        if k not in p: miss.append(k)
        elif p[k].get("kind") == "assumption": miss.append(f"{k} (assumption)")
    return miss


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--ids", nargs="*"); ap.add_argument("--check", action="store_true")
    ap.add_argument("--out", default="sites"); a = ap.parse_args()
    dirs = [p.parent for p in sorted(pathlib.Path(a.out).glob("*/site.json"))]
    if a.ids: dirs = [d for d in dirs if d.name in a.ids]
    if not dirs: sys.exit("no sites/<id>/site.json found; run 01_sites.py first")
    for sd in dirs:
        if not a.check: write_site(sd)
        print(f"{sd.name}: " + (", ".join(check(sd)) or "complete"))


if __name__ == "__main__":
    main()
