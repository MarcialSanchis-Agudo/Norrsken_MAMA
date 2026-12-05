"""Site map rows from the merged repository (Norrsken_MAMA_fork, branch blocks-3-5). Read only: uses `git show`.

    python3 docs/site_pages/build_overview_fork.py [--repo ../Norrsken_MAMA_fork] [--branch blocks-3-5]

Writes docs/site_pages/sites_overview.json as {rows, meta}, same columns as build_overview.py so the dashboard reads
it unchanged. Differences from build_overview.py:
  - flow comes from priors.json (GloFAS via Open-Meteo, Filip's stage B, median corrected by SMHI gauges), not
    from sites/screen.csv; W_max_m = Q50 / 6.5 m2/s as in 02_screen.py.
  - share_days_q_ge_6_5 and the agents' columns are null: that branch has neither screen.csv nor the agent survey.
  - result_current is null: this script does not import that branch's hk/contract.py. The branch's own last commit
    says the 30 sites were rerun on its code; meta records the commit.
"""
import argparse
import datetime as dt
import json
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--repo", default=os.path.abspath(os.path.join(HERE, "..", "..", "..", "Norrsken_MAMA_fork")))
ap.add_argument("--branch", default="blocks-3-5")
a = ap.parse_args()


def git(*args):
    return subprocess.run(["git", "-C", a.repo, *args], capture_output=True, text=True, check=True).stdout


def show(path):
    try:
        return json.loads(git("show", f"{a.branch}:{path}"))
    except subprocess.CalledProcessError:
        return None


def num(v):
    try:
        x = float(v)
        return x if x == x else None
    except (TypeError, ValueError):
        return None


def median(p):
    if not isinstance(p, dict):
        return None
    return num(p.get("median", p.get("value")))


commit = git("log", "-1", "--format=%h %ci %s", a.branch).strip()
ids = sorted({p.split("/")[1] for p in git("ls-tree", "-r", "--name-only", a.branch, "sites").split()
              if p.endswith("/result.json")})
rows = []
for sid in ids:
    s = show(f"sites/{sid}/site.json") or {}
    pr = show(f"sites/{sid}/priors.json") or {}
    r = show(f"sites/{sid}/result.json") or {}
    q50, q95 = median(pr.get("Q50_m3s")), median(pr.get("Q95_m3s"))
    cr = r.get("criteria") or {}
    nf = r.get("net_energy_flag") or {}
    nm = (r.get("next_measurements") or [{}])[0] or {}
    rc = pr.get("reservoir_control") or {}
    rows.append({
        "id": sid,
        "name": (s.get("name") or sid).split(" ")[0],
        "river": s.get("river"),
        "lat": num((s.get("outlet") or {}).get("lat")),
        "lon": num((s.get("outlet") or {}).get("lon")),
        "outlet_verified": bool((s.get("outlet") or {}).get("verified")),
        "P_MW": num((s.get("plant") or {}).get("P_MW")),
        "Q50_m3s": round(q50, 1) if q50 is not None else None,
        "Q95_m3s": round(q95, 1) if q95 is not None else None,
        "W_max_m": round(q50 / 6.5, 1) if q50 is not None else None,
        "share_days_q_ge_6_5": None,
        "map_check": bool((s.get("shype") or {}).get("needs_map_check")),
        "downstream_control_site_json": (s.get("downstream_control") or {}).get("type", "unknown"),
        "agents_verdict": None, "agents_value": None,
        "agents_reach": {1.0: "reservoir below", 0.0: "free-flowing below"}.get(num(rc.get("value")), "unknown"),
        "agent_levels": None, "agent_shype": None, "agents_conflict_with_site_json": False,
        "has_result": bool(r),
        "result_current": None,
        "class": r.get("class"),
        "p_suitable": r.get("p_suitable"),
        "p_depth": (cr.get("depth") or {}).get("p"),
        "p_velocity": (cr.get("velocity") or {}).get("p"),
        "p_zone": (cr.get("zone") or {}).get("p"),
        "net_energy_status": nf.get("status"),
        "net_energy_median_loss_over_gain": nf.get("median_loss_over_gain"),
        "next_measurement": nm.get("name"),
        "next_measurement_share_of_uncertainty": nm.get("gain_fraction_of_H"),
        "assumed_inputs": ", ".join(k for k, v in pr.items() if isinstance(v, dict) and v.get("kind") == "assumption"),
        "result_generated_at": r.get("generated_at"),
        "flow_source": (pr.get("Q50_m3s") or {}).get("source"),
    })

meta = [
    {"label": "build_overview_fork.py", "value": open(os.path.abspath(__file__), encoding="utf-8").read(), "type": "code", "lang": "python"},
    {"label": "Inputs", "value": f"{a.repo} branch {a.branch} at {commit}: sites/*/site.json, priors.json, result.json"},
    {"label": "Built", "value": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
]
out = os.path.join(HERE, "sites_overview.json")
json.dump({"rows": rows, "meta": meta}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"{len(rows)} sites from {a.branch} ({commit}) -> {out}")
for c in ("suitable", "uncertain", "unsuitable"):
    print(f"  {c}: {sum(1 for r in rows if r['class'] == c)}")
for r in sorted(rows, key=lambda r: -(r["p_suitable"] or 0))[:8]:
    print(f"  {r['id']:6s} {r['name'][:12]:12s} {r['class']:10s} p={r['p_suitable']}  Q50={r['Q50_m3s']}  net={r['net_energy_status']}  next={r['next_measurement']}")
