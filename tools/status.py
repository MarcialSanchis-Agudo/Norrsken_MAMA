#!/usr/bin/env python3
"""Which pipeline outputs exist, per country, and the exact command that fills each gap. Offline, reads files only.
Usage: python tools/status.py [--countries SE NO] [--show 15]
"""
import argparse, json, pathlib, sys

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent
AUTO = ROOT / "auto"
OUT = AUTO / "stage_b"
STEPS = [  # label, file in auto/stage_b/<id>/, script
    ("flow 6", "flow_glofas.json", "stage_b/b_flow_glofas.py"),
    ("control 5", "downstream_control.json", "stage_b/b_control.py"),
    ("widths 7", "reach.csv", "stage_b/b_widths.py"),
    ("dem 3/4/8", "dem.json", "stage_b/b_dem.py"),
    ("outlet 2", "outlet.json", "stage_b/b_outlet.py"),
    ("hourly B2", "fdc.csv", "stage_b/b_hourly.py"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--countries", nargs="*")
    ap.add_argument("--show", type=int, default=12, help="how many missing ids to print per step")
    a = ap.parse_args()
    cf = AUTO / "candidates.csv"
    if not cf.exists():
        sys.exit("auto/candidates.csv missing: run python 06_stage_a_candidates.py first (see HANDOVER.md)")
    c = pd.read_csv(cf)
    if a.countries:
        c = c[c.country.isin([x.upper() for x in a.countries])]
    meta = AUTO / "candidates_meta.json"
    if meta.exists():
        m = json.loads(meta.read_text())
        print(f"stage A: {m.get('date')}, countries {m.get('countries')}, min_mw {m.get('min_mw')}, "
              f"candidates/country {m.get('candidates_per_country')}")
    rows, gaps = [], []
    for cc, g in c.groupby("country"):
        r = {"country": cc, "candidates": len(g)}
        for label, fname, script in STEPS:
            have = [i for i in g.id if (OUT / i / fname).exists()]
            r[label] = len(have)
            miss = [i for i in g.id if i not in have]
            if miss and (OUT / g.id.iloc[0]).parent.exists() and script_exists(script):
                gaps.append((cc, label, script, miss))
        r["top15 csv"] = "yes" if (AUTO / f"top15_{cc}.csv").exists() else "-"
        rows.append(r)
    t = pd.DataFrame(rows)
    print(t.to_string(index=False) if len(t) else "no candidates for these countries")
    for name in ("top15_europe.csv", "reaches.geojson", "europe_analysis.md", "flow_band.json"):
        print(f"auto/{name}: {'yes' if (AUTO / name).exists() else 'MISSING'}")
    sites = sorted(p.name for p in (ROOT / "sites").glob("*") if p.is_dir()) if (ROOT / "sites").exists() else []
    print(f"sites/: {len(sites)} site folders")
    if gaps:
        print("\nGaps (each command reruns only the missing ids; caches make repeats cheap):")
        for cc, label, script, miss in gaps:
            ids = " ".join(miss[:a.show]) + (" ..." if len(miss) > a.show else "")
            print(f"  {cc} {label}: {len(miss)} missing -> python -u {script} --ids {ids}")
    for log in sorted(AUTO.glob("log_*.txt")):
        n_fail = sum("FAILED" in l for l in log.read_text(errors="replace").splitlines())
        if n_fail:
            print(f"  {log.name}: {n_fail} lines with FAILED")


def script_exists(script):
    return (ROOT / script).exists()


if __name__ == "__main__":
    main()
