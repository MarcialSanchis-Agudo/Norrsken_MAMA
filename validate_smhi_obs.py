#!/usr/bin/env python3
"""One-off check: GloFAS (Open-Meteo) and S-HYPE against MEASURED SMHI daily discharge, 2010-2024.

Stations (SMHI open hydro-obs API, parameter 1 = daily, corrected-archive):
  Sollefteå KRV 2133    -> H716 Sollefteå      (Ångermanälven)
  Lasele KRV 1736       -> H361 Lasele         (Ångermanälven)
  Stornorrfors KRV 1734 -> H48 Stornorrfors    (Umeälven)
Needs auto/stage_b/<id>/discharge.csv and smhi_compare.json, i.e. run first:
  python stage_b/b_flow_glofas.py --ids H716 H361 H48 --validate-smhi
Writes auto/flow_band.json: GloFAS/measured ratios and the lognormal band that b_flow_glofas.py puts into
priors.json (Q50_m3s, Q95_m3s). Band rule (Filip, 2026-12-04): gsd covers the observed (uncorrected)
ratios; the median is divided by the mean ratio only if GloFAS errs the same way at all stations:
Q50 if it underestimates everywhere, Q95 if it overestimates everywhere.
Usage: python validate_smhi_obs.py [--selftest]
"""
import io, json, math, sys

import pandas as pd

import hydro_common as hc

OBS_URL = ("https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/1/station/{sid}/"
           "period/corrected-archive/data.csv")
STATIONS = [(2133, "Sollefteå KRV", "H716"), (1736, "Lasele KRV", "H361"), (1734, "Stornorrfors KRV", "H48")]
GSD_FLOOR = 1.1
BAND_JSON = hc.AUTO / "flow_band.json"


def parse_obs(text):
    """SMHI hydro-obs CSV: metadata lines, then 'Datum ...;Vattenföring ...;Kvalitet;;'. -> Series, meta."""
    lines = text.lstrip("﻿").splitlines()
    meta = dict(zip(lines[0].split(";"), lines[1].split(";")))
    h = next(i for i, l in enumerate(lines) if l.startswith("Datum"))
    d = pd.read_csv(io.StringIO("\n".join(lines[h:])), sep=";", usecols=[0, 1, 2], header=0,
                    names=["time", "Q", "quality"])
    s = pd.Series(pd.to_numeric(d.Q, errors="coerce").values, index=pd.to_datetime(d.time, errors="coerce"))
    return s[s.index.notna()].dropna(), meta, d.quality.value_counts().to_dict()


def load_obs(sid):
    p = hc.download(OBS_URL.format(sid=sid), hc.CACHE / "smhi_obs" / f"q_daily_{sid}.csv")
    return parse_obs(p.read_text(encoding="utf-8"))


def stats3(s):
    st = hc.flow_stats(s)
    return {"mean": st["Q_mean"], "Q50": st["Q50"], "Q95": st["Q95_exceeded"]}


def band(ratios, direction):
    """Lognormal band from model/measured ratios. direction: 'over' corrects only if all ratios > 1,
    'under' only if all < 1, None never. gsd covers the uncorrected ratios (kept wide on purpose)."""
    corr = (direction == "over" and all(r > 1 for r in ratios)) or (direction == "under" and all(r < 1 for r in ratios))
    c = sum(ratios) / len(ratios) if corr else 1.0
    gsd = max(GSD_FLOOR, math.exp(max(abs(math.log(r)) for r in ratios)))
    return {"ratios": [round(r, 3) for r in ratios], "mean_ratio": round(sum(ratios) / len(ratios), 3),
            "corrected": corr, "direction": direction, "median_divisor": round(c, 3), "gsd": round(gsd, 3),
            "n_stations": len(ratios)}


def run():
    rows = []
    for sid, sname, pid in STATIONS:
        obs, meta, qual = load_obs(sid)
        d = hc.AUTO / "stage_b" / pid
        if not (d / "discharge.csv").exists() or not (d / "smhi_compare.json").exists():
            sys.exit(f"missing {d}/discharge.csv or smhi_compare.json; run "
                     f"python stage_b/b_flow_glofas.py --ids {pid} --validate-smhi")
        g = pd.read_csv(d / "discharge.csv"); g = pd.Series(g.Q_m3s.values, index=pd.to_datetime(g.time))
        sc = json.loads((d / "smhi_compare.json").read_text())
        sh = hc.fetch_smhi_discharge(sc["subid"], hc.CACHE / "smhi")
        sh = pd.Series(sh.Q_m3s.values, index=pd.to_datetime(sh.time))
        j = pd.concat({"obs": obs, "glofas": g, "shype": sh}, axis=1)
        j = j[(j.index.year >= hc.YEARS[0]) & (j.index.year <= hc.YEARS[1])].dropna()
        so, sg, ss = stats3(j.obs), stats3(j.glofas), stats3(j.shype)
        r = {"station": f"{sname} {sid}", "plant": pid, "station_lat": float(meta.get("Stationens latitud", "nan")),
             "station_lon": float(meta.get("Stationens longitud", "nan")), "n_days": len(j),
             "shype_subid": sc["subid"], "shype_area_ratio": sc.get("area_ratio_smhi_hr"),
             "obs_quality_codes": qual}
        for k in ("mean", "Q50", "Q95"):
            r[f"obs_{k}"] = round(so[k], 1)
            r[f"glofas/obs_{k}"] = round(sg[k] / so[k], 3)
            r[f"shype/obs_{k}"] = round(ss[k] / so[k], 3)
        r["r_daily_glofas"] = round(float(j.glofas.corr(j.obs)), 3)
        r["r_daily_shype"] = round(float(j.shype.corr(j.obs)), 3)
        ar = sc.get("area_ratio_smhi_hr")
        r["note"] = (f"S-HYPE subcatchment {sc['subid']} drains {ar:.2f} x the HydroRIVERS area: likely the wrong "
                     f"subcatchment (04_auto_screen.pick_by_area); S-HYPE ratios here are not meaningful. "
                     f"Does not affect the main pipeline (GloFAS)." if ar and not (1 / 1.5 <= ar <= 1.5) else "")
        rows.append(r)
    t = pd.DataFrame(rows)
    out = {"date": pd.Timestamp.now().strftime("%Y-%m-%d"), "years": list(hc.YEARS),
           "stations": [r["station"] for r in rows], "per_station": rows,
           "Q50": band(list(t["glofas/obs_Q50"]), "under"),
           "Q95": band(list(t["glofas/obs_Q95"]), "over")}
    hc.AUTO.mkdir(exist_ok=True)
    BAND_JSON.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    cols = ["station", "plant", "n_days", "obs_mean", "glofas/obs_mean", "shype/obs_mean", "glofas/obs_Q50",
            "shype/obs_Q50", "glofas/obs_Q95", "shype/obs_Q95", "r_daily_glofas", "r_daily_shype", "shype_area_ratio"]
    with pd.option_context("display.width", 250):
        print(t[cols].to_string(index=False))
    for r in rows:
        if r["note"]:
            print(f"NOTE {r['station']} ({r['plant']}): {r['note']}")
    print(f"\nQ50 band: {out['Q50']}\nQ95 band: {out['Q95']}\nwritten {BAND_JSON}")


def selftest():
    txt = ("﻿Stationsnamn;StationsId;Stationsnät;Stationens latitud;Stationens longitud\n"
           "TEST KRV;1;SMHIs stationsnät;63.0;17.0\n\nParameternamn;Enhet\nVattenföring (Dygn);m³/s\n\n"
           "Datum (svensk sommartid);Vattenföring (Dygn);Kvalitet;;\n"
           "2010-01-01;343;G;;;Tidsperiod (fr.o.m.) = 1966-01-01\n2010-01-02;459.5;G;;;x\n2010-01-03;;G;;;\n")
    s, meta, q = parse_obs(txt)
    assert list(s.values) == [343.0, 459.5] and meta["StationsId"] == "1" and q == {"G": 3}
    st = stats3(pd.Series(range(1, 366), dtype=float)); assert st["Q95"] < st["Q50"]
    b = band([1.3, 1.6, 1.2], "over")                 # all overestimate -> corrected by mean 1.367
    assert b["corrected"] and abs(b["median_divisor"] - 4.1 / 3) < 1e-3 and abs(b["gsd"] - 1.6) < 1e-9
    assert all(1 / b["gsd"] - 1e-9 <= r / b["median_divisor"] <= b["gsd"] + 1e-9 for r in b["ratios"])
    assert not band([1.3, 1.6, 1.2], "under")["corrected"]
    b = band([0.803, 0.861, 0.985], "under")          # the observed Q50 case: divisor 0.883, gsd 1.245
    assert b["corrected"] and abs(b["median_divisor"] - 0.883) < 1e-3 and abs(b["gsd"] - 1.245) < 1e-3
    b = band([1.3, 0.8, 1.2], "over")                 # mixed -> no correction, spread covers 0.8 and 1.3
    assert not b["corrected"] and b["median_divisor"] == 1.0 and abs(b["gsd"] - 1.3) < 1e-9
    assert band([1.0, 1.02, 0.99], None)["gsd"] == GSD_FLOOR
    print("validate_smhi_obs selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else run()
