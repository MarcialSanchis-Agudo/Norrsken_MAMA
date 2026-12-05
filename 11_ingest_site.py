"""Log evidence for the input files that Blocks 1 and 2 delivered for a site.

    python3 11_ingest_site.py --site H716

Blocks 1 and 2 write site.json, reach.csv and priors.json; this script checks them and appends one evidence entry
per input (input.site, input.reach, input.flow_regime, input.priors), each with the kind its own sources state.
An input that has not changed since its last entry is not logged again. `ledger.mjs run` calls this first.
"""
import argparse
import hashlib
import os
import sys

from hk import contract as c
from hk import montecarlo as mc

BY = "block5.ingest"


def file_sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]


def prior_kind(spec):
    k = (spec or {}).get("kind", "assumption")
    return c.KIND_ALIASES.get(k, k if k in c.KINDS else "assumption")


def worst(kinds):
    """assumption if any part is assumed, else model if any part is modelled, else observation."""
    return "assumption" if "assumption" in kinds else "model" if "model" in kinds else "observation"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--root", default=os.path.dirname(os.path.abspath(__file__)))
    a = ap.parse_args()
    d = c.site_dir(a.root, a.site)
    paths = {n: os.path.join(d, n) for n in ("site.json", "reach.csv", "priors.json")}
    missing = [n for n, p in paths.items() if not os.path.exists(p)]
    if missing:
        sys.exit(f"{a.site}: cannot ingest, missing {', '.join(missing)}")

    site = c.read_json(paths["site.json"])
    rs, rw, rsd = c.read_reach(paths["reach.csv"])                       # raises on empty widths
    priors = c.read_json(paths["priors.json"])
    mc.resolve_priors(priors, site, rs, rw, rsd)                         # raises on a missing required prior
    with open(paths["reach.csv"], encoding="utf-8") as f:
        reach_text = f.read()

    ctl = (site.get("downstream_control") or {}).get("type", "unknown")
    rc = priors.get("reservoir_control") or {}
    if ctl == "unknown" and rc.get("dist") in ("fixed", "point") and rc.get("kind") != "assumption":
        ctl = "reservoir" if float(rc["value"]) > 0.5 else "free"      # control delivered through priors.json
    verified = bool((site.get("outlet") or {}).get("verified"))
    flow = [priors.get("Q50_m3s"), priors.get("Q95_m3s") or priors.get("q95_ratio")]
    geom = {k: priors.get(k) for k in ("d_mean_m", "bed_slope")}
    entries = [
        ("input.site", paths["site.json"], "model" if verified and ctl != "unknown" else "assumption",
         {"outlet_verified": verified, "downstream_control": ctl},
         (site.get("outlet") or {}).get("source") or "site.json"),
        ("input.reach", paths["reach.csv"],
         "assumption" if "ASSUMPTION" in reach_text else "observation" if "survey" in reach_text.lower() and "not surveyed" not in reach_text.lower() else "model",
         {"stations": len(rs), "width_m_min": min(rw), "width_m_max": max(rw)}, "reach.csv source column"),
        ("input.flow_regime", paths["priors.json"], worst([prior_kind(p) for p in flow]),
         {"Q50_m3s": (flow[0] or {}).get("median", (flow[0] or {}).get("value"))}, (flow[0] or {}).get("source") or "priors.json"),
        ("input.priors", paths["priors.json"], worst([prior_kind(p) for p in geom.values()]),
         {k: prior_kind(v) for k, v in geom.items()}, "priors.json: kind of d_mean_m and bed_slope"),
    ]
    last = {}
    for e in c.read_evidence(d):
        if e["need"].startswith("input."):
            last[e["need"]] = e
    wrote = []
    for need, path, kind, value, source in entries:
        sha = file_sha(path)
        prev = last.get(need)
        if prev and isinstance(prev.get("value"), dict) and prev["value"].get("file_sha") == sha and prev["kind"] == kind:
            continue
        c.append_evidence(d, need, dict(value, file_sha=sha), kind, source, BY)
        wrote.append(f"{need} ({kind})")
    print(f"{a.site}: " + ("logged " + ", ".join(wrote) if wrote else "inputs unchanged, nothing logged"))


if __name__ == "__main__":
    main()
