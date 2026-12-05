"""One row per screened site for the site map and site cards. Read only: writes nothing inside sites/.

Run from the repository root:   python3 docs/site_pages/build_overview.py
Writes docs/site_pages/sites_overview.json as {rows, meta}; meta carries this script's own text.

Columns come from files already in the repository, each named in `source_*` fields:
  site.json            name, river, coordinates (JRC plant point), installed power, downstream_control
  sites/screen.csv     median and low flow, width, share of days with q >= 6.5 m2/s, map-check flag
  sites/feedback_survey_reservoir_control.json   the agents' verdict on the reach below the plant
  result.json          class, p_suitable, criteria, net-energy flag, top next measurement (if a result exists)
  hk/contract.py       whether that result is still current for today's inputs and code
"""
import csv
import datetime as dt
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from hk import contract as c  # noqa: E402

S = os.path.join(ROOT, "sites")
screen = {r["id"]: r for r in csv.DictReader(open(os.path.join(S, "screen.csv"), encoding="utf-8"))}
survey_p = os.path.join(S, "feedback_survey_reservoir_control.json")
survey = {r["site"]: r for r in json.load(open(survey_p, encoding="utf-8"))["rows"]} if os.path.exists(survey_p) else {}


def num(v):
    try:
        x = float(v)
        return x if x == x else None
    except (TypeError, ValueError):
        return None


rows = []
for sid in sorted(os.listdir(S)):
    d = os.path.join(S, sid)
    sp = os.path.join(d, "site.json")
    if not os.path.isfile(sp):
        continue
    s = json.load(open(sp, encoding="utf-8"))
    if s.get("synthetic") or sid.startswith("synthetic"):
        continue
    sc = screen.get(sid, {})
    sv = survey.get(sid, {})
    props = {p["agent"]: p.get("value") for p in sv.get("proposals", [])}
    row = {
        "id": sid,
        "name": (s.get("name") or sid).split(" ")[0],
        "river": s.get("river"),
        "lat": num((s.get("outlet") or {}).get("lat")),
        "lon": num((s.get("outlet") or {}).get("lon")),
        "outlet_verified": bool((s.get("outlet") or {}).get("verified")),
        "P_MW": num((s.get("plant") or {}).get("P_MW")),
        "Q50_m3s": num(sc.get("Q50")),
        "Q95_m3s": num(sc.get("Q95_exceeded")),
        "W_max_m": num(sc.get("W_max_m")),
        "share_days_q_ge_6_5": num(sc.get("share_days_Q_ge_65")),
        "map_check": sc.get("map_check") == "True",
        "downstream_control_site_json": (s.get("downstream_control") or {}).get("type", "unknown"),
        "agents_verdict": sv.get("status"),
        "agents_value": sv.get("value"),
        "agents_reach": {1: "reservoir below", 0: "free-flowing below"}.get(sv.get("value"), "unknown"),
        "agent_levels": props.get("nap_levels"),
        "agent_shype": props.get("shype_topology"),
        "agents_conflict_with_site_json": bool(sv.get("conflict")),
        "has_result": False,
    }
    rp = os.path.join(d, "result.json")
    if os.path.isfile(rp):
        r = json.load(open(rp, encoding="utf-8"))
        cr = r.get("criteria") or {}
        nf = r.get("net_energy_flag") or {}
        nm = (r.get("next_measurements") or [{}])[0] or {}
        row.update({
            "has_result": True,
            "result_current": r.get("state_version") == c.state_version(d),
            "class": r.get("class"),
            "p_suitable": r.get("p_suitable"),
            "p_depth": (cr.get("depth") or {}).get("p"),
            "p_velocity": (cr.get("velocity") or {}).get("p"),
            "p_zone": (cr.get("zone") or {}).get("p"),
            "net_energy_status": nf.get("status"),
            "net_energy_median_loss_over_gain": nf.get("median_loss_over_gain"),
            "next_measurement": nm.get("name"),
            "next_measurement_share_of_uncertainty": nm.get("gain_fraction_of_H"),
            "assumed_inputs": ", ".join(k for k, v in (json.load(open(os.path.join(d, "priors.json"))) if os.path.exists(os.path.join(d, "priors.json")) else {}).items()
                                        if isinstance(v, dict) and v.get("kind") == "assumption"),
            "result_generated_at": r.get("generated_at"),
        })
    rows.append(row)

here = os.path.abspath(__file__)
meta = [
    {"label": "build_overview.py", "value": open(here, encoding="utf-8").read(), "type": "code", "lang": "python"},
    {"label": "Inputs", "value": "sites/*/site.json, sites/screen.csv, sites/feedback_survey_reservoir_control.json, sites/*/result.json, sites/*/priors.json"},
    {"label": "Built", "value": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
]
out = os.path.join(os.path.dirname(here), "sites_overview.json")
json.dump({"rows": rows, "meta": meta}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"{len(rows)} sites -> {out}")
for r in rows:
    print(f"  {r['id']:6s} {r['name'][:13]:13s} Q50 {r['Q50_m3s']}  W {r['W_max_m']}  agents: {r['agents_verdict']}/{r['agents_reach']}  "
          f"result: {r.get('class', '-')}{' (stale)' if r['has_result'] and not r.get('result_current') else ''}")
