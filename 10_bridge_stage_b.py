"""Assemble the inputs of Blocks 3 to 5 for a site from Block 1's stage B outputs.

    python3 10_bridge_stage_b.py --all            # every site in auto/stage_b/
    python3 10_bridge_stage_b.py --ids H716 H326

Reads  auto/stage_b/<id>/reach.csv, priors.json, dem.json, downstream_control.json and sites/<id>/site.json
Writes sites/<id>/reach.csv and sites/<id>/priors.json

It never edits site.json and never overwrites a reach.csv or priors.json that it did not write itself. Every
source it writes starts with "auto:", Block 1's mark for values a later automatic step may replace. The
downstream control goes into priors.json as `reservoir_control`, so site.json stays as Block 1 wrote it.
Depth is in no open dataset: `d_mean_m` is an assumption (lognormal, median 5 m, factor 2), as Block 1 specifies.
A site whose stage B widths are incomplete is skipped and listed.
"""
import argparse
import csv
import json
import os
import shutil

MARK = "10_bridge_stage_b.py"
D_MEAN = {"dist": "lognormal", "median": 5.0, "gsd": 2.0, "kind": "assumption",
          "source": "auto: no depth data in any open dataset; wide prior centred on the 5 m criterion (Block 1 default)"}


def read_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def ours(path):
    """True if the file is absent or was written by this script."""
    if not os.path.exists(path):
        return True
    with open(path, encoding="utf-8") as f:
        head = f.read(4000)
    return "bridge_stage_b.py" in head or "auto:" in head   # also files written before the rename


def bridge(root, sid):
    sb, sd = os.path.join(root, "auto", "stage_b", sid), os.path.join(root, "sites", sid)
    need = {n: os.path.join(sb, n) for n in ("reach.csv", "priors.json", "dem.json", "downstream_control.json")}
    missing = [n for n, p in need.items() if not os.path.exists(p)]
    if missing or not os.path.exists(os.path.join(sd, "site.json")):
        return "skipped: missing " + ", ".join(missing or ["sites/<id>/site.json"])
    with open(need["reach.csv"], newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if len(rows) < 2 or any((r.get("width_m") or "").strip().lower() in ("", "nan") for r in rows):
        return "skipped: stage B widths incomplete"

    flow, dem, ctl = read_json(need["priors.json"]), read_json(need["dem.json"]), read_json(need["downstream_control.json"])
    if "Q50_m3s" not in flow or not ("Q95_m3s" in flow or "q95_ratio" in flow):
        return "skipped: no flow priors"
    kind = ctl.get("type", "unknown")
    priors = {"_written_by": MARK}
    for k in ("Q50_m3s", "Q95_m3s", "q95_ratio"):
        if k in flow:
            priors[k] = flow[k]
    priors["bed_slope"] = (dem.get("priors") or {}).get("bed_slope") or {
        "dist": "lognormal", "median": 2e-4, "gsd": 3.0, "kind": "assumption", "source": "auto: no slope from the DEM; Block 1 default"}
    priors["d_mean_m"] = D_MEAN
    priors["reservoir_control"] = (
        {"dist": "bernoulli", "p": 0.5, "kind": "assumption", "source": "auto: downstream control unknown"} if kind == "unknown" else
        {"dist": "fixed", "value": 1.0 if kind == "reservoir" else 0.0, "kind": "model", "source": ctl.get("source") or "downstream_control.json"})
    priors["pool_drop_low_m"] = (
        {"dist": "uniform", "low": 0.0, "high": 1.0, "kind": "assumption", "source": "auto: regulated level range of the pool not known"}
        if kind != "free" else {"dist": "fixed", "value": 0.0, "kind": "model", "source": "auto: free outfall, no pool"})

    out_reach, out_pri = os.path.join(sd, "reach.csv"), os.path.join(sd, "priors.json")
    if not ours(out_reach) or not ours(out_pri):
        return "skipped: sites/<id>/ holds hand-made reach.csv or priors.json"
    shutil.copyfile(need["reach.csv"], out_reach)
    with open(out_pri, "w", encoding="utf-8") as f:
        json.dump(priors, f, indent=1, ensure_ascii=False)
        f.write("\n")
    return f"ok: control {kind}, widths {min(float(r['width_m']) for r in rows):.0f} to {max(float(r['width_m']) for r in rows):.0f} m"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--ids", nargs="*")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    ids = sorted(os.listdir(os.path.join(a.root, "auto", "stage_b"))) if a.all else (a.ids or [])
    done = 0
    for sid in ids:
        msg = bridge(a.root, sid)
        done += msg.startswith("ok")
        print(f"{sid}: {msg}")
    print(f"{done} of {len(ids)} sites ready for Blocks 3 to 5")


if __name__ == "__main__":
    main()
