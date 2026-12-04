#!/usr/bin/env python3
"""Stage-0 screen from files already in sites/ (no network).

For each site with a discharge.csv it reports:
  W_max_m       widest channel whose SECTION-MEAN can still carry q = 6.5 m2/s at the median flow (5 m x 1.3 m/s).
                A flag, not a reject: a 10 x 20 m zone in a deeper, faster thalweg can pass in a wider channel.
  A_max_m2      largest wetted area with mean velocity >= 1.3 m/s at the median flow
  H_implied_m   head that makes the S-HYPE mean flow reproduce JRC annual generation (eta = 0.9)
  shared_subid  other plants that were given the same S-HYPE series
A large gap between H_implied_m and the real head means the river flow is not the turbine flow.
Usage: python 02_screen.py            (writes sites/screen.csv)
       python 02_screen.py --selftest
"""
import json, pathlib, sys
import pandas as pd

G, RHO, ETA = 9.81, 1000.0, 0.9
H_MIN, U_MIN = 5.0, 1.3


def screen(q, annual_gwh):
    q50, qmean = q.quantile(0.5), q.mean()
    out = {"Q50": q50, "Q95_exceeded": q.quantile(0.05), "W_max_m": q50 / (H_MIN * U_MIN), "A_max_m2": q50 / U_MIN,
           "share_days_Q_ge_65": float((q >= H_MIN * U_MIN * 10).mean())}
    out["H_implied_m"] = annual_gwh * 1e9 / 8760 / (RHO * G * ETA * qmean) if annual_gwh else None
    return out


def selftest():
    q = pd.Series([200.0] * 100)
    s = screen(q, annual_gwh=RHO * G * ETA * 200 * 30 * 8760 / 1e9)   # 30 m head by construction
    assert abs(s["H_implied_m"] - 30) < 1e-9 and abs(s["W_max_m"] - 200 / 6.5) < 1e-12 and abs(s["A_max_m2"] - 200 / 1.3) < 1e-12
    print("selftest ok")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    rows = []
    for sj in sorted(pathlib.Path("sites").glob("*/site.json")):
        dq = sj.parent / "discharge.csv"
        if not dq.exists():
            continue
        site = json.loads(sj.read_text()); q = pd.read_csv(dq).Q_m3s
        r = {"id": site["id"], "name": site["name"].split(" ")[0], "subid": site["shype"]["subid"],
             "map_check": site["shype"]["needs_map_check"], "dam_height_JRC_m": site["plant"]["dam_height_m"],
             "head_m": site["plant"].get("head_m")}
        r |= screen(q, site["plant"]["annual_GWh"])
        rows.append(r)
    if not rows:
        print("no sites with discharge.csv; run 01_sites.py --discharge first"); return
    t = pd.DataFrame(rows)
    t["shared_subid"] = t.groupby("subid").id.transform(lambda s: ",".join(s) if len(s) > 1 else "")
    t = t.round({"Q50": 0, "Q95_exceeded": 0, "W_max_m": 0, "A_max_m2": 0, "H_implied_m": 1, "share_days_Q_ge_65": 3})
    t.to_csv("sites/screen.csv", index=False); print(t.to_string(index=False))


if __name__ == "__main__":
    main()
