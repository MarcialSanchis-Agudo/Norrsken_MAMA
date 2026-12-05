"""Compare the S-HYPE flow assigned to each site with SMHI gauged discharge nearby. Run on a Mac with internet.

    python3 docs/gauges/smhi_gauge_check.py                     # H716 H326 H385 H361
    python3 docs/gauges/smhi_gauge_check.py H402 H3287          # any sites/<id>
    python3 docs/gauges/smhi_gauge_check.py --selftest          # no network

No account needed (SMHI open data, HydroObs, parameter 1 = daily mean discharge).
NOT VERIFIED: the HydroObs URLs and CSV layout were not tested from the machine this was written on (SMHI is not
reachable there). The CSV parser only keeps lines that start with a date and takes the first number after it.

Caveat on what this can show: Filip's series is S-HYPE "Total stationskorrigerad vattenföring", i.e. already corrected
towards gauges where they exist. Agreement with a gauge on the same reach is therefore expected and is NOT an
independent validation of S-HYPE. What the check does show: whether the plant point got the right river (main stem vs
tributary vs bypassed reach). A gauge on the same river that disagrees by a large factor flags a wrong join.

Writes docs/gauges/gauge_check.csv: site, station key/name/river distance, overlap days, Q50/Q95 of both, ratio,
and Nash-Sutcliffe efficiency (NSE) of the daily series.
"""
import json
import math
import os
import re
import sys
import urllib.request

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
API = "https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/1"
RAW = os.path.join(HERE, "raw")
MAX_KM = 40.0
DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def km(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


def get(url, path):
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as r, open(path, "wb") as f:
            f.write(r.read())
    return path


def parse_csv(text):
    rows = []
    for line in text.splitlines():
        m = DATE.match(line)
        if not m:
            continue
        rest = re.split(r"[;,]", line[m.end():])
        for tok in rest:
            tok = tok.strip().replace(",", ".")
            try:
                rows.append((m.group(1), float(tok)))
                break
            except ValueError:
                continue
    s = pd.Series({pd.Timestamp(d): v for d, v in rows}, dtype=float)
    return s.sort_index()


def stats(model, obs):
    j = pd.concat([model.rename("m"), obs.rename("o")], axis=1).dropna()
    if len(j) < 365:
        return {"overlap_days": len(j)}
    nse = 1 - ((j.m - j.o) ** 2).sum() / ((j.o - j.o.mean()) ** 2).sum()
    return {"overlap_days": len(j),
            "Q50_model": round(j.m.quantile(0.5), 1), "Q50_gauge": round(j.o.quantile(0.5), 1),
            "Q95_model": round(j.m.quantile(0.05), 1), "Q95_gauge": round(j.o.quantile(0.05), 1),
            "ratio_Q50_model_over_gauge": round(j.m.quantile(0.5) / j.o.quantile(0.5), 2) if j.o.quantile(0.5) > 0 else None,
            "NSE": round(float(nse), 2)}


def site_inputs(sid):
    d = os.path.join(ROOT, "sites", sid)
    site = json.load(open(os.path.join(d, "site.json"), encoding="utf-8"))
    q = pd.read_csv(os.path.join(d, "discharge.csv"), parse_dates=["time"]).set_index("time")["Q_m3s"]
    return site, q


def selftest():
    rng = np.random.default_rng(1)
    t = pd.date_range("2010-01-01", periods=1500)
    obs = pd.Series(300 + 120 * np.sin(np.arange(1500) / 58) + rng.normal(0, 10, 1500), index=t)
    text = "Stationsnamn;X\nDatum;Vattenföring;Kvalitet\n" + "\n".join(f"{d:%Y-%m-%d};{v:.3f};G" for d, v in obs.items())
    parsed = parse_csv(text)
    ok = len(parsed) == 1500 and abs(parsed.iloc[10] - round(obs.iloc[10], 3)) < 1e-9
    print("PASS" if ok else "FAIL", "CSV parser keeps 1500 dated rows")
    same = stats(obs, obs)
    ok2 = same["NSE"] == 1.0 and same["ratio_Q50_model_over_gauge"] == 1.0
    print("PASS" if ok2 else "FAIL", "identical series: NSE 1, ratio 1")
    trib = stats(0.3 * obs, obs)
    ok3 = trib["ratio_Q50_model_over_gauge"] == 0.3 and trib["NSE"] < 0
    print("PASS" if ok3 else "FAIL", f"tributary at 30 %: ratio {trib['ratio_Q50_model_over_gauge']}, NSE {trib['NSE']}")
    ok4 = abs(km(63.0, 17.0, 63.0, 18.0) - 50.5) < 0.5
    print("PASS" if ok4 else "FAIL", "distance 1 deg lon at 63N ~ 50.5 km")
    good = ok and ok2 and ok3 and ok4
    print("selftest", "passed" if good else "FAILED")
    return 0 if good else 1


def main(ids):
    st = json.load(open(get(API + ".json", os.path.join(RAW, "stations_param1.json")), encoding="utf-8"))["station"]
    out = []
    for sid in ids:
        site, q = site_inputs(sid)
        lat, lon = site["outlet"]["lat"], site["outlet"]["lon"]
        near = sorted(((km(lat, lon, s["latitude"], s["longitude"]), s) for s in st), key=lambda x: x[0])
        near = [(d, s) for d, s in near if d <= MAX_KM][:4]
        if not near:
            out.append({"site": sid, "station": None, "note": f"no gauge within {MAX_KM} km"})
            continue
        for d, s in near:
            key = s["key"]
            url = f"{API}/station/{key}/period/corrected-archive/data.csv"
            try:
                path = get(url, os.path.join(RAW, f"station_{key}.csv"))
                obs = parse_csv(open(path, encoding="utf-8", errors="replace").read())
            except Exception as e:                       # noqa: BLE001 (report and continue)
                out.append({"site": sid, "station": key, "station_name": s.get("name"), "km": round(d, 1), "note": f"download failed: {e}"})
                continue
            row = {"site": sid, "site_name": site.get("name"), "station": key, "station_name": s.get("name"),
                   "km": round(d, 1), "active": s.get("active")}
            row.update(stats(q, obs))
            out.append(row)
    df = pd.DataFrame(out)
    path = os.path.join(HERE, "gauge_check.csv")
    df.to_csv(path, index=False)
    print(df.to_string(index=False))
    print(f"-> {path}")
    print("Read: ratio near 1 and NSE high on a same-river gauge = right river. Ratio far from 1 = check the join.")


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--selftest" in args:
        sys.exit(selftest())
    main(args or ["H716", "H326", "H385", "H361"])
