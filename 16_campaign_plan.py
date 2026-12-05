"""Where to go next: a measurement plan across all sites with a current result.

    python3 16_campaign_plan.py --budget 10 [--include-synthetic]

Reads  sites/<id>/result.json (Block 4's next_measurements) and measurement_catalogue.json (cost units)
Writes sites/campaign.json

A site is left out if its result is stale (run `node ledger/ledger.mjs run --site <id>` first).
"""
import argparse
import datetime as dt
import os

from hk import campaign
from hk import contract as c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--budget", type=float, default=10.0, help="in cost units, see measurement_catalogue.json")
    ap.add_argument("--include-synthetic", action="store_true")
    a = ap.parse_args()
    cat = c.read_json(os.path.join(a.root, "measurement_catalogue.json"))
    units = cat["cost_units"]
    sites_dir = os.path.join(a.root, "sites")

    cands, sites, skipped = [], [], []
    for sid in sorted(os.listdir(sites_dir)):
        d = os.path.join(sites_dir, sid)
        rpath = os.path.join(d, "result.json")
        if not os.path.isfile(rpath):
            continue
        site = c.read_json(os.path.join(d, "site.json"))
        if site.get("synthetic") and not a.include_synthetic:
            continue
        r = c.read_json(rpath)
        if r.get("state_version") != c.state_version(d) or not r.get("next_measurements"):
            skipped.append({"site": sid, "reason": "result is stale or Block 4 has not run"})
            continue
        kinds = {}
        for e in c.read_evidence(d):
            if e["need"].startswith("input."):
                kinds[e["need"]] = e["kind"]
        assumed = sorted(k for k, v in kinds.items() if v == "assumption")
        sites.append({"site": sid, "name": site.get("name"), "class": r["class"], "p_suitable": r["p_suitable"],
                      "provisional": bool(assumed), "assumed_inputs": assumed})
        for m in r["next_measurements"]:
            cands.append({"site": sid, "measurement": m["id"], "name": m["name"], "cost_class": m["cost_class"],
                          "cost": units[m["cost_class"]], "gain_bits": m["gain_bits"], "p_resolve": m.get("p_resolve", 0.0),
                          "p_to_suitable": m.get("p_to_suitable", 0.0), "class_now": r["class"]})

    chosen, left = campaign.greedy_plan(cands, a.budget)
    for i, r in enumerate(chosen, 1):
        r["rank"] = i
    undecided = [r for r in chosen if r["class_now"] == "uncertain"]
    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "budget_units": a.budget, "cost_units": units,
        "cost_units_note": cat.get("cost_units_note"),
        "rule": "information about the class per unit cost; one measurement per site per round",
        "sites": sites, "plan": chosen,
        "totals": {"cost": sum(r["cost"] for r in chosen),
                   "expected_information_bits": round(sum(r["gain_bits"] for r in chosen), 4),
                   "expected_uncertain_sites_settled": round(sum(r["p_resolve"] for r in undecided), 3),
                   "uncertain_sites_measured": len(undecided)},
        "left_out": [{"site": r["site"], "measurement": r["measurement"], "reason": r["reason"]} for r in left
                     if r["reason"] == "over budget"],
        "skipped_sites": skipped,
        "caveat": "gains assume a measurement pins its inputs exactly, so they are upper bounds",
    }
    c.write_json(os.path.join(sites_dir, "campaign.json"), out)

    print(f"{len(sites)} sites, budget {a.budget:g} units -> {len(chosen)} measurements, cost {out['totals']['cost']:g}, "
          f"{out['totals']['expected_information_bits']} bits expected")
    for r in chosen:
        print(f"  {r['rank']}. {r['site']:16s} {r['measurement']:16s} cost {r['cost']:>4g}  gain {r['gain_bits']:.3f} bits  "
              f"P(settles class) {r['p_resolve']:.2f}  site is {r['class_now']}")
    for s in skipped:
        print(f"  skipped {s['site']}: {s['reason']}")


if __name__ == "__main__":
    main()
