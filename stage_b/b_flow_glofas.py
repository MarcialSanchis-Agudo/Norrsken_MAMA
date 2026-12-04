#!/usr/bin/env python3
"""Stage B, step 6: daily discharge for each candidate from GloFAS v4 via the Open-Meteo Flood API.

The trap: the GloFAS cell (~5 km, 0.05 deg) at the plant point is often not the river (Forsmo: 0.09 m3/s
in the nearest cell, 447 and 680 m3/s one cell away). So, per candidate:
  1. query the 5 x 5 neighbourhood (+-0.1 deg, cell centres on the 0.05-deg grid) around the SNAPPED
     river point for one year (--match-year, cheap: ~2.6 rate-limit units per cell-year),
  2. pick the cell whose mean best matches HydroRIVERS DIS_AV_CMS at the snapped segment
     (score = |ln(mean / DIS_AV)| + 0.02 per grid step from the centre, so near cells win ties);
     flag if the ratio is outside 0.5-2, or if another cell matches about as well but carries a clearly
     different flow (above/below a confluence: check on a map),
  3. fetch 2010-2024 for that one cell only (~39 units), write discharge.csv and flow_glofas.json.
Open-Meteo free tier: 600 units per minute (seen in the X-RateLimit headers on 2026-12-04); the script
pauses when fewer than 150 remain. Every response is cached in cache/openmeteo/.

--validate-smhi (Sweden only, never part of the main pipeline): S-HYPE subcatchment by drained-area match
(04_auto_screen.pick_by_area), daily S-HYPE 2010-2024, and a comparison (mean, Q50, Q95 ratios, daily r and NSE).

Outputs in auto/stage_b/<id>/: discharge.csv (time,Q_m3s,kind,source), flow_glofas.json, smhi_compare.json,
priors.json (Q50_m3s, Q95_m3s as lognormals with the band from auto/flow_band.json, see validate_smhi_obs.py;
point values if that file is missing). flow_glofas.json carries regulated_low_flow (JRC type HDAM).
Usage:
  python stage_b/b_flow_glofas.py --selftest
  python stage_b/b_flow_glofas.py --ids H326 H716 [--validate-smhi]
  python stage_b/b_flow_glofas.py --all [--countries SE NO]
"""
import argparse, json, math, pathlib, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pandas as pd  # noqa: E402

import hydro_common as hc  # noqa: E402

API = "https://flood-api.open-meteo.com/v1/flood"
STEP, HALF = 0.05, 2            # GloFAS v4 grid and neighbourhood half-width in cells (5 x 5)
RATIO_OK = (0.5, 2.0)
DIST_PENALTY = 0.02             # per grid step, tie-break only
AMBIG_SCORE, AMBIG_FLOW = 0.15, 1.25
OUT = ROOT / "auto" / "stage_b"


# ---------------------------------------------------------------- pure logic (tested offline)

def grid_centres(lat, lon, half=HALF, step=STEP):
    """Cell centres (lat, lon, ring) of the (2*half+1)^2 GloFAS cells around the cell containing the point."""
    clat = math.floor(lat / step) * step + step / 2
    clon = math.floor(lon / step) * step + step / 2
    return [(round(clat + i * step, 4), round(clon + j * step, 4), max(abs(i), abs(j)))
            for i in range(-half, half + 1) for j in range(-half, half + 1)]


def parse_response(data):
    """Open-Meteo returns a dict for one location and a list for several. -> list of (lat, lon, Series)."""
    items = data if isinstance(data, list) else [data]
    out = []
    for it in items:
        d = it.get("daily", {})
        s = pd.Series(pd.to_numeric(pd.Series(d.get("river_discharge", [])), errors="coerce").values,
                      index=pd.to_datetime(d.get("time", [])), dtype=float)
        out.append((float(it["latitude"]), float(it["longitude"]), s))
    return out


def pick_cell(cells, target):
    """cells: list of dicts with lat, lon, ring, mean. Returns (best, ranked list, flags)."""
    flags = []
    good = [c for c in cells if c["mean"] is not None and c["mean"] > 0]
    if not good or not target or target <= 0:
        return None, [], ["no GloFAS cell with positive flow, or no HydroRIVERS mean to match"]
    for c in good:
        c["ratio"] = c["mean"] / target
        c["score"] = abs(math.log(c["ratio"])) + DIST_PENALTY * c["ring"]
    ranked = sorted(good, key=lambda c: c["score"])
    best = ranked[0]
    if not (RATIO_OK[0] <= best["ratio"] <= RATIO_OK[1]):
        flags.append(f"GloFAS/HydroRIVERS mean ratio {best['ratio']:.2f} outside {RATIO_OK[0]}-{RATIO_OK[1]}")
    for c in ranked[1:]:
        if c["score"] - best["score"] <= AMBIG_SCORE and max(c["mean"], best["mean"]) / min(c["mean"], best["mean"]) >= AMBIG_FLOW:
            flags.append(f"ambiguous cell: ({c['lat']}, {c['lon']}) {c['mean']:.0f} m3/s matches almost as well as "
                         f"{best['mean']:.0f} m3/s (confluence?)")
            break
    return best, ranked, flags


def discharge_table(series, src):
    s = series.dropna()
    return pd.DataFrame({"time": s.index.strftime("%Y-%m-%d"), "Q_m3s": s.values.round(3),
                         "kind": "model", "source": src})


def flow_priors(q50, q95, band, src, regulated=(False, "")):
    """priors.json entries Q50_m3s and Q95_m3s. band: auto/flow_band.json (validate_smhi_obs.py) or None.
    Lognormal: median = GloFAS value / median_divisor, gsd covers the GloFAS/measured ratios."""
    out = {}
    for key, val in (("Q50", q50), ("Q95", q95)):
        b = (band or {}).get(key)
        if b:
            e = {"dist": "lognormal", "median": round(val / b["median_divisor"], 2), "gsd": b["gsd"], "kind": "model",
                 "source": (f"{src}; band from GloFAS/measured {key} at SMHI {', '.join(band['stations'])} "
                            f"({band['years'][0]}-{band['years'][1]}), ratios {b['ratios']}, gsd covers them"
                            + (f"; median = GloFAS / {b['median_divisor']} (mean ratio): GloFAS "
                               f"{'overestimated' if b['median_divisor'] > 1 else 'underestimated'} {key} at all "
                               f"{len(b['ratios'])} stations; correction comes from {len(b['ratios'])} regulated Swedish "
                               f"stations, applied Europe-wide" if b["corrected"] else "; no median correction"))}
        else:
            e = {"dist": "point", "value": round(val, 2), "kind": "model",
                 "source": f"{src}; no flow band yet (run validate_smhi_obs.py)"}
        if key == "Q95":
            e["source"] += "; Q95 = flow exceeded 95% of days (5th percentile)"
            if regulated[0]:
                e["source"] += (f"; regulated_low_flow ({regulated[1]}): low-water depth is set by the reservoir "
                                f"level, not by Q95; do not use Q95 for the depth test")
        out[f"{key}_m3s"] = e
    return out


def load_band(path=None):
    p = pathlib.Path(path or (ROOT / "auto" / "flow_band.json"))
    return json.loads(p.read_text()) if p.exists() else None


def compare(glofas, ref):
    """Daily comparison, ref = reference series (S-HYPE). Both pandas Series indexed by date."""
    j = pd.concat({"g": glofas, "r": ref}, axis=1).dropna()
    if len(j) < 30:
        return {"n_days": int(len(j))}
    sg, sr = hc.flow_stats(j.g), hc.flow_stats(j.r)
    nse = 1 - ((j.g - j.r) ** 2).sum() / ((j.r - j.r.mean()) ** 2).sum()
    return {"n_days": int(len(j)), "mean_ratio": round(sg["Q_mean"] / sr["Q_mean"], 3),
            "Q50_ratio": round(sg["Q50"] / sr["Q50"], 3), "Q95_ratio": round(sg["Q95_exceeded"] / max(sr["Q95_exceeded"], 1e-9), 3),
            "r_daily": round(float(j.g.corr(j.r)), 3), "nse_daily": round(float(nse), 3),
            "glofas": {k: round(v, 1) for k, v in sg.items()}, "shype": {k: round(v, 1) for k, v in sr.items()}}


# ---------------------------------------------------------------- network

class Budget:
    def __init__(self):
        self.cost, self.calls = 0.0, 0

    def note(self, meta):
        if meta.get("cached"):
            return
        self.calls += 1; self.cost += meta.get("X-RateLimit-Cost", 0)
        if meta.get("X-RateLimit-Remaining", 1e9) < 150:
            print("Open-Meteo minute budget nearly used; pausing 61 s", file=sys.stderr); time.sleep(61)


def fetch(session, pts, start, end, budget):
    params = {"latitude": ",".join(f"{p[0]:.4f}" for p in pts), "longitude": ",".join(f"{p[1]:.4f}" for p in pts),
              "daily": "river_discharge", "start_date": start, "end_date": end, "cell_selection": "nearest"}
    data, meta = hc.http_json(session, API, params, subdir="openmeteo")
    budget.note(meta)
    return parse_response(data)


def run_site(row, session, budget, match_year):
    flags = []
    lat, lon, target = float(row.snap_lat), float(row.snap_lon), float(row.Q_mean_hr)
    pts = grid_centres(lat, lon)
    res = fetch(session, pts, f"{match_year}-01-01", f"{match_year}-12-31", budget)
    cells, seen = [], set()
    for (plat, plon, ring), (glat, glon, s) in zip(pts, res):
        key = (round(glat, 3), round(glon, 3))
        if key in seen:
            continue
        seen.add(key)
        cells.append({"lat": glat, "lon": glon, "ring": ring, "mean": float(s.mean()) if s.notna().any() else None})
    best, ranked, f2 = pick_cell(cells, target)
    flags += f2
    out = {"id": row.id, "snap_lat": lat, "snap_lon": lon, "target_Q_mean_hr_m3s": target,
           "match_period": str(match_year), "n_cells": len(cells),
           "alternatives": [{k: (round(c[k], 3) if isinstance(c[k], float) else c[k]) for k in ("lat", "lon", "ring", "mean", "ratio")}
                            for c in ranked[:6]]}
    if best is None:
        out["flags"] = flags; return out
    full = fetch(session, [(best["lat"], best["lon"])], f"{hc.YEARS[0]}-01-01", f"{hc.YEARS[1]}-12-31", budget)
    glat, glon, s = full[0]
    if (round(glat, 3), round(glon, 3)) != (round(best["lat"], 3), round(best["lon"], 3)):
        flags.append(f"full-period request returned cell ({glat}, {glon}) instead of ({best['lat']}, {best['lon']})")
    n_exp = (pd.Timestamp(f"{hc.YEARS[1]}-12-31") - pd.Timestamp(f"{hc.YEARS[0]}-01-01")).days + 1
    cov = s.notna().sum() / n_exp
    if cov < 0.9:
        flags.append(f"GloFAS series only {cov:.0%} complete")
    src = (f"{hc.AUTO_TAG} GloFAS v4 via Open-Meteo Flood API, cell ({glat:.3f}, {glon:.3f}) chosen from 5x5 by mean-flow "
           f"match to HydroRIVERS DIS_AV_CMS {target:.0f} m3/s (ratio {best['ratio']:.2f}, {match_year}); "
           f"{hc.YEARS[0]}-{hc.YEARS[1]}")
    st = hc.flow_stats(s.dropna())
    out |= {"cell_lat": glat, "cell_lon": glon, "ring": best["ring"], "ratio_match": round(best["ratio"], 3),
            "Q_mean_m3s": round(st["Q_mean"], 2), "Q50_m3s": round(st["Q50"], 2), "Q95_m3s": round(st["Q95_exceeded"], 2),
            "Q05_m3s": round(st["Q05_exceeded"], 2), "n_days": st["n_days"], "coverage": round(float(cov), 3),
            "ratio_full_mean_hr": round(st["Q_mean"] / target, 3), "flags": flags, "source": src,
            "Q95_convention": "flow exceeded 95% of days (5th percentile)"}
    d = OUT / row.id; d.mkdir(parents=True, exist_ok=True)
    discharge_table(s, src).to_csv(d / "discharge.csv", index=False)
    reg = hc.regulated_low_flow(getattr(row, "type", None))
    out |= {"regulated_low_flow": reg[0], "regulated_reason": reg[1]}
    (d / "flow_glofas.json").write_text(json.dumps(out, indent=1))
    pri = flow_priors(st["Q50"], st["Q95_exceeded"], load_band(), src, reg)
    (d / "priors.json").write_text(json.dumps(pri, indent=1, ensure_ascii=False))
    return out


def validate_smhi(row, session, glofas_series):
    lat, lon = float(row.snap_lat), float(row.snap_lon)
    river, ch = hc.smhi_chain(lat, lon, steps=4, session=session)
    if not ch:
        return {"id": row.id, "error": "no SMHI subcatchment at snapped point"}
    k, ratio, ok = hc.pick_by_area(ch, float(row.upland_km2))
    sub = ch[k]["subid"]
    q = hc.fetch_smhi_discharge(sub, _mk(hc.CACHE / "smhi"), session)
    ref = pd.Series(q.Q_m3s.values, index=pd.to_datetime(q.time))
    res = {"id": row.id, "smhi_river": river, "subid": sub, "point_subid": ch[0]["subid"],
           "area_ratio_smhi_hr": round(ratio, 3), "area_ok": bool(ok), "source": q.source.iloc[0]}
    res |= compare(glofas_series, ref)
    d = OUT / row.id; d.mkdir(parents=True, exist_ok=True)
    (d / "smhi_compare.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    return res


def _mk(p):
    p.mkdir(parents=True, exist_ok=True); return p


# ---------------------------------------------------------------- selftest

def selftest():
    import tempfile
    # grid: 25 distinct centres on the .025 offsets, the centre cell contains the point
    g = grid_centres(63.2669, 17.2044)
    assert len({(a, b) for a, b, _ in g}) == 25 and (63.275, 17.225, 0) in g, g[12]
    assert all(abs(round((a - 0.025) / STEP) * STEP + 0.025 - a) < 1e-6 for a, _, _ in g)
    # Forsmo type: nearest cell 0.09 m3/s, one cell away 447 (Ångermanälven) and 680 (below Faxälven)
    cells = [{"lat": a, "lon": b, "ring": r, "mean": 0.09 if r == 0 else (3.0 if r == 2 else 1.0)} for a, b, r in g]
    cells[7]["mean"], cells[13]["mean"] = 447.0, 680.0
    best, ranked, flags = pick_cell(cells, 450.0)
    assert best["mean"] == 447.0 and not any("outside" in f for f in flags), (best, flags)
    best, _, _ = pick_cell(cells, 690.0)
    assert best["mean"] == 680.0
    best, _, flags = pick_cell(cells, 3000.0)
    assert best["mean"] == 680.0 and any("outside" in f for f in flags)
    best, _, flags = pick_cell(cells, 550.0)                       # halfway: 447 and 680 both plausible
    assert any("ambiguous" in f for f in flags)
    assert pick_cell([{"lat": 0, "lon": 0, "ring": 0, "mean": None}], 100)[0] is None
    # response parsing: dict and list, nulls kept as NaN then dropped
    one = {"latitude": 63.275, "longitude": 17.225, "daily": {"time": ["2019-01-01", "2019-01-02"], "river_discharge": [1.0, None]}}
    assert len(parse_response(one)) == 1 and parse_response([one, one])[1][2].isna().sum() == 1
    # exceedance convention on a seasonal series, and the discharge.csv contract
    t = pd.date_range("2010-01-01", "2012-12-31")
    s = pd.Series([300 + 250 * math.sin(2 * math.pi * i / 365) for i in range(len(t))], index=t)
    st = hc.flow_stats(s)
    assert st["Q95_exceeded"] < st["Q50"] < st["Q05_exceeded"] and (s >= st["Q95_exceeded"]).mean() >= 0.945
    dt = discharge_table(s.where(s.index.day != 1), hc.AUTO_TAG + " test")
    assert list(dt.columns) == ["time", "Q_m3s", "kind", "source"] and len(dt) == len(s) - 36 and set(dt.kind) == {"model"}
    # comparison metrics: identical series -> NSE 1, scaled series -> mean ratio
    c = compare(s, s); assert c["nse_daily"] == 1.0 and c["mean_ratio"] == 1.0
    assert abs(compare(1.5 * s, s)["mean_ratio"] - 1.5) < 1e-9
    # priors with band: lognormal around GloFAS / divisor; regulated sites say "do not use Q95 for depth"
    band = {"stations": ["A 1", "B 2"], "years": [2010, 2024],
            "Q50": {"ratios": [0.8, 0.9], "median_divisor": 0.85, "gsd": 1.25, "corrected": True},
            "Q95": {"ratios": [1.4, 1.6], "median_divisor": 1.5, "gsd": 1.07, "corrected": True}}
    pr = flow_priors(300.0, 150.0, band, "src", (True, "JRC type HDAM (storage dam)"))
    assert abs(pr["Q50_m3s"]["median"] - 352.94) < 0.01 and "underestimated Q50" in pr["Q50_m3s"]["source"] and pr["Q95_m3s"]["median"] == 100.0 and pr["Q95_m3s"]["kind"] == "model"
    assert "overestimated Q95" in pr["Q95_m3s"]["source"] and "regulated Swedish" in pr["Q95_m3s"]["source"] and "do not use Q95" in pr["Q95_m3s"]["source"]
    assert "do not use Q95" not in pr["Q50_m3s"]["source"]
    pr = flow_priors(300.0, 150.0, None, "src")
    assert pr["Q50_m3s"]["dist"] == "point" and pr["Q95_m3s"]["value"] < pr["Q50_m3s"]["value"]
    # funnel: stage B refuses non-candidates
    with tempfile.TemporaryDirectory() as td:
        f = pathlib.Path(td) / "candidates.csv"
        pd.DataFrame({"id": ["H326"], "snap_lat": [63.27], "snap_lon": [17.2], "Q_mean_hr": [450.0]}).to_csv(f, index=False)
        try:
            hc.load_candidates(["H716"], path=f); raise AssertionError("non-candidate reached stage B")
        except hc.NotACandidate:
            pass
    print("b_flow_glofas selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ids", nargs="*"); ap.add_argument("--all", action="store_true", help="every candidate")
    ap.add_argument("--countries", nargs="*", help="with --all: only these countries")
    ap.add_argument("--match-year", type=int, default=2019)
    ap.add_argument("--validate-smhi", action="store_true", help="Sweden only: compare with SMHI S-HYPE")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.ids and not a.all:
        sys.exit("give --ids ... or --all")
    cand = hc.load_candidates(a.ids)
    if a.all and a.countries:
        cand = cand[cand.country.isin([c.upper() for c in a.countries])]
    import requests
    session, budget, rows, vals = requests.Session(), Budget(), [], []
    for i, r in enumerate(cand.itertuples(), 1):
        try:
            o = run_site(r, session, budget, a.match_year)
        except Exception as e:
            print(f"[{i}/{len(cand)}] {r.id}: FAILED {str(e)[:200]}", file=sys.stderr); continue
        rows.append({k: o.get(k) for k in ("id", "target_Q_mean_hr_m3s", "ratio_match", "ring", "Q_mean_m3s", "Q50_m3s", "Q95_m3s")}
                    | {"name": str(r.name)[:20], "flags": "; ".join(o.get("flags", []))})
        print(f"[{i}/{len(cand)}] {r.id} Q50={o.get('Q50_m3s')} ratio={o.get('ratio_match')}  "
              f"(Open-Meteo units used so far {budget.cost:.0f}, {budget.calls} live calls)", file=sys.stderr)
        if a.validate_smhi and getattr(r, "country", "SE") == "SE" and "Q50_m3s" in o:
            dq = pd.read_csv(OUT / r.id / "discharge.csv")
            try:
                v = validate_smhi(r, session, pd.Series(dq.Q_m3s.values, index=pd.to_datetime(dq.time)))
            except Exception as e:
                v = {"id": r.id, "error": str(e)[:200]}
            vals.append(v)
    t = pd.DataFrame(rows)
    with pd.option_context("display.width", 220, "display.max_colwidth", 90):
        print(t.to_string(index=False) if len(t) else "no sites done")
        if vals:
            cols = ["id", "subid", "point_subid", "area_ratio_smhi_hr", "n_days", "mean_ratio", "Q50_ratio", "Q95_ratio",
                    "r_daily", "nse_daily", "error"]
            v = pd.DataFrame(vals)
            print("\nGloFAS vs SMHI S-HYPE (ratios = GloFAS / S-HYPE):")
            print(v[[c for c in cols if c in v]].to_string(index=False))
    print(f"Open-Meteo: {budget.calls} live calls, {budget.cost:.0f} rate-limit units")


if __name__ == "__main__":
    main()
