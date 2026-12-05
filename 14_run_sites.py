"""Run Blocks 3 to 5 for many sites and write one summary table.

    python3 14_run_sites.py --all [--jobs 2] [--scenarios]
    python3 14_run_sites.py --ids H716 H326

Per site: 11_ingest_site.py (evidence for the inputs), 12_hydraulic_twin.py (class), 13_next_measurement.py (next measurement),
optionally 15_scenarios.py, then the ledger check. Writes sites/summary.csv, best p_suitable first.
A site without reach.csv or priors.json is skipped (run 10_bridge_stage_b.py or tools/provisional_site.py first).
"""
import argparse
import csv
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor


def one(root, sid, scenarios, draws):
    d = os.path.join(root, "sites", sid)
    steps = [[sys.executable, "11_ingest_site.py", "--site", sid], [sys.executable, "12_hydraulic_twin.py", "--site", sid, "--draws", str(draws)],
             [sys.executable, "13_next_measurement.py", "--site", sid]]
    if scenarios:
        steps.append([sys.executable, "15_scenarios.py", "--site", sid])
    for cmd in steps:
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
        if r.returncode != 0:
            return {"site": sid, "status": f"failed at {cmd[1]}: {(r.stderr or r.stdout).strip().splitlines()[-1][:160]}"}
    chk = subprocess.run(["node", "ledger/ledger.mjs", "check", "--site", sid], cwd=root, capture_output=True, text=True)
    with open(os.path.join(d, "result.json"), encoding="utf-8") as f:
        res = json.load(f)
    with open(os.path.join(d, "site.json"), encoding="utf-8") as f:
        site = json.load(f)
    nm = (res.get("next_measurements") or [{}])[0]
    row = {"site": sid, "name": site.get("name"), "class": res["class"], "p_suitable": res["p_suitable"],
           "p_depth": res["criteria"]["depth"]["p"], "p_velocity": res["criteria"]["velocity"]["p"],
           "net_energy_flag": res["net_energy_flag"]["status"], "next_measurement": nm.get("id"),
           "next_gain_bits": nm.get("gain_bits"), "next_p_resolve": nm.get("p_resolve"),
           "zone_within_100_m": (res.get("zone_location") or {}).get("share_with_a_zone_starting_within_100_m"),
           "status": "ok" if chk.returncode == 0 else "ledger check failed"}
    if scenarios:
        with open(os.path.join(d, "scenarios.json"), encoding="utf-8") as f:
            sc = json.load(f)
        row["scenario_p_min"], row["scenario_p_max"] = sc["p_suitable_range"]
        row["class_is_robust"] = sc["class_is_robust"]
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--ids", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--draws", type=int, default=100_000)
    ap.add_argument("--scenarios", action="store_true")
    a = ap.parse_args()
    sites = os.path.join(a.root, "sites")
    ids = a.ids or []
    if a.all:
        ids = sorted(s for s in os.listdir(sites) if all(os.path.exists(os.path.join(sites, s, f)) for f in ("site.json", "reach.csv", "priors.json")))
    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        rows = list(ex.map(lambda s: one(a.root, s, a.scenarios, a.draws), ids))
    ok = sorted((r for r in rows if "class" in r), key=lambda r: -r["p_suitable"])
    bad = [r for r in rows if "class" not in r]
    if ok:
        cols = list(ok[0])
        with open(os.path.join(sites, "summary.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(ok)
    for r in ok:
        print(f"{r['site']:7s} {str(r['name'])[:22]:22s} {r['class']:10s} p {r['p_suitable']:.3f}  depth {r['p_depth']:.2f} vel {r['p_velocity']:.2f}  "
              f"next: {r['next_measurement']}  {r['status']}")
    for r in bad:
        print(f"{r['site']:7s} {r['status']}")
    counts = {}
    for r in ok:
        counts[r["class"]] = counts.get(r["class"], 0) + 1
    print(f"{len(ok)} sites run: " + ", ".join(f"{v} {k}" for k, v in sorted(counts.items())) + (f"; {len(bad)} failed" if bad else ""))


if __name__ == "__main__":
    main()
