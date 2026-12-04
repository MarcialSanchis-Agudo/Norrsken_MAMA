#!/usr/bin/env python3
"""Stage A of the Europe-wide funnel (block 1, step 1): every JRC plant -> HydroRIVERS -> candidates.

Offline after two downloads (JRC CSV, HydroRIVERS Europe), both cached in cache/.
  1. Snap every JRC plant of each country to its river (hydro_common.snap_point; rule in its docstring:
     500 m, then up to --far-snap-m (2 km) for rivers >= q-min, flagged "far snap").
     All plants are snapped, including small ones, because step 5 needs them as "next plant downstream".
  2. Cheap proxy from HydroRIVERS only:
       Q_mean  = DIS_AV_CMS at the snapped segment (WaterGAP long-term mean, model)
       W_est   = 4.0 * Q_mean**0.5     rough Leopold-Maddock hydraulic-geometry fit, NOT a measurement
       q_proxy = 0.8 * Q_mean / W_est  (0.8*Q_mean as a rough median), m2/s
     Note q_proxy = 0.2*sqrt(Q_mean), so the ranking is a ranking by mean flow. The real width comes in stage B.
  3. Drop: no river found, Q_mean < --q-min (20 m3/s), P < --min-mw. Keep the top
     --candidates-per-country (40) per country by q_proxy. --include-ids forces plants in (flagged).

Outputs:
  auto/stage_a_all.csv     every plant of the selected countries, with snap result and drop_reason
  auto/candidates.csv      the candidates only (the ONLY input of stage B, see hydro_common.load_candidates)
  auto/candidates_meta.json  arguments, date, counts per country

Usage:
  python 06_stage_a_candidates.py --selftest
  python 06_stage_a_candidates.py --countries SE --min-mw 10
  python 06_stage_a_candidates.py --countries ALL --min-mw 10 --candidates-per-country 40
"""
import argparse, json, sys, time

import pandas as pd

import hydro_common as hc

W_COEF, W_EXP = 4.0, 0.5
Q50_OVER_QMEAN = 0.8
EMPTY_SNAP = {"hyriv_id": None, "next_down": None, "snap_dist_m": None, "upland_km2": None, "Q_mean_hr": None,
              "snap_x": None, "snap_y": None, "main_riv": None, "dist_dn_km": None, "snap_tier": None,
              "snap_flags": ""}


def proxy(q_mean):
    w = W_COEF * q_mean ** W_EXP
    return w, Q50_OVER_QMEAN * q_mean / w


def snap_plants(plants, pts, rivers, far_m=hc.FAR_SNAP_M):
    """plants: DataFrame (JRC rows); pts: shapely Points in EPSG:3035, same order. Returns DataFrame."""
    si = rivers.sindex
    rows = []
    for (_, r), p in zip(plants.iterrows(), pts):
        s = hc.snap_point(p, rivers, si, far_m=far_m)
        rows.append(dict(EMPTY_SNAP) if s is None else s)
    out = pd.concat([plants.reset_index(drop=True), pd.DataFrame(rows)], axis=1)
    if len(out):
        lon, lat = hc.to_lonlat(out.snap_x.astype(float).values, out.snap_y.astype(float).values)
        out["snap_lon"], out["snap_lat"] = lon, lat
    return out


def select_candidates(t, n=40, q_min=hc.Q_MIN, min_mw=10.0, include_ids=()):
    """Pure: adds W_est_m, q_proxy, drop_reason, is_candidate, rank_proxy (within country)."""
    t = t.copy()
    q = pd.to_numeric(t.Q_mean_hr, errors="coerce")
    w, qp = proxy(q)
    t["W_est_m"], t["q_proxy"] = w.round(1), qp.round(3)
    reason = pd.Series("", index=t.index)
    reason[t.installed_capacity_MW.fillna(0) < min_mw] = f"P < {min_mw:g} MW"
    reason[(reason == "") & (q < q_min)] = f"Q_mean < {q_min:g} m3/s"
    reason[t.hyriv_id.isna()] = "no river found (tier 1 or 2)"
    t["drop_reason"] = reason
    ok = t[reason == ""].sort_values(["country_code", "q_proxy", "installed_capacity_MW"], ascending=[True, False, False])
    ok["rank_proxy"] = ok.groupby("country_code").cumcount() + 1
    t["rank_proxy"] = ok.rank_proxy
    t["is_candidate"] = t.rank_proxy.le(n).fillna(False).astype(bool)
    t.loc[(reason == "") & ~t.is_candidate, "drop_reason"] = f"not in top {n} of country"
    forced = t.id.isin(include_ids) & t.hyriv_id.notna() & ~t.is_candidate
    t.loc[forced, "is_candidate"] = True
    t.loc[forced, "snap_flags"] = (t.loc[forced, "snap_flags"].fillna("") + "; forced by --include-ids ("
                                   + t.loc[forced, "drop_reason"] + ")").str.lstrip("; ")
    t.loc[forced, "drop_reason"] = ""
    t["H_implied_hr_m"] = [None if pd.isna(x) else round(x, 1) for x in
                           (hc.h_implied(g, qq) for g, qq in zip(t.avg_annual_generation_GWh, q))]
    reg = [hc.regulated_low_flow(x) for x in t.type]
    t["regulated_low_flow"], t["regulated_reason"] = [r[0] for r in reg], [r[1] for r in reg]
    t.loc[t.type == "HPHS", "snap_flags"] = (t.loc[t.type == "HPHS", "snap_flags"].fillna("") + "; pumped storage").str.lstrip("; ")
    return t


CAND_COLS = ["id", "name", "country_code", "installed_capacity_MW", "type", "lat", "lon", "dam_height_m",
             "avg_annual_generation_GWh", "hyriv_id", "next_down", "main_riv", "dist_dn_km", "snap_lat", "snap_lon",
             "snap_dist_m", "snap_tier", "upland_km2", "Q_mean_hr", "W_est_m", "q_proxy", "H_implied_hr_m", "rank_proxy", "regulated_low_flow", "regulated_reason", "snap_flags"]


def run(countries, min_mw, n, q_min, include_ids, far_m=hc.FAR_SNAP_M):
    import geopandas as gpd
    jrc = hc.load_jrc()
    if countries != ["ALL"]:
        unknown = set(countries) - set(jrc.country_code)
        if unknown:
            sys.exit(f"no JRC plants for {sorted(unknown)}; JRC codes are {sorted(jrc.country_code.unique())} (note UK, EL)")
        jrc = jrc[jrc.country_code.isin(countries)]
    parts = []
    for cc, plants in jrc.groupby("country_code"):
        t0 = time.time()
        rivers = hc.load_hydrorivers(cc, hc.country_bbox(plants))
        pts = gpd.GeoSeries(gpd.points_from_xy(plants.lon, plants.lat), crs=4326).to_crs(hc.CRS_EU)
        parts.append(snap_plants(plants, list(pts), rivers, far_m))
        print(f"{cc}: {len(plants)} plants snapped against {len(rivers)} river segments in {time.time() - t0:.0f} s",
              file=sys.stderr)
    allp = select_candidates(pd.concat(parts, ignore_index=True), n, q_min, min_mw, include_ids)
    hc.AUTO.mkdir(exist_ok=True)
    allp.drop(columns=["snap_x", "snap_y"]).to_csv(hc.AUTO / "stage_a_all.csv", index=False)
    cand = allp[allp.is_candidate].sort_values(["country_code", "rank_proxy"])[CAND_COLS]
    cand = cand.rename(columns={"country_code": "country"})
    for c in ("hyriv_id", "next_down", "main_riv"):
        cand[c] = cand[c].astype("Int64")
    cand.to_csv(hc.CANDIDATES_CSV, index=False)
    counts = {cc: {"plants": int((allp.country_code == cc).sum()), "candidates": int((cand.country == cc).sum()),
                   "dropped": allp[allp.country_code == cc].drop_reason
                   .value_counts().drop("", errors="ignore").to_dict()}
              for cc in sorted(allp.country_code.unique())}
    meta = {"date": time.strftime("%Y-%m-%d"), "countries": countries, "min_mw": min_mw,
            "candidates_per_country": n, "q_min_m3s": q_min, "snap_m": hc.SNAP_M, "far_snap_m": far_m, "include_ids": list(include_ids),
            "proxy": f"q_proxy = {Q50_OVER_QMEAN}*Q_mean / ({W_COEF}*Q_mean^{W_EXP}); width is a rough Leopold-Maddock fit",
            "sources": {"plants": hc.JRC_URL, "rivers": hc.HYDRORIVERS_URL}, "counts": counts}
    (hc.AUTO / "candidates_meta.json").write_text(json.dumps(meta, indent=1))
    show = ["id", "name", "country", "installed_capacity_MW", "Q_mean_hr", "q_proxy", "snap_dist_m", "rank_proxy", "snap_flags"]
    with pd.option_context("display.max_colwidth", 45, "display.width", 200):
        print(cand[show].assign(name=cand.name.str[:22]).groupby("country").head(10).to_string(index=False))
    for cc, c in counts.items():
        print(f"{cc}: {c['plants']} plants -> {c['candidates']} candidates "
              f"({int((cand[cand.country == cc].snap_tier == 2).sum())} by far snap); dropped {c['dropped']}")
    missing = [i for i in include_ids if i not in set(cand.id)]
    if missing:
        print(f"WARNING --include-ids not added (no river found or not in these countries): {missing}",
              file=sys.stderr)
    return cand


def selftest():
    import geopandas as gpd
    from shapely.geometry import Point
    # end to end on synthetic rivers (hydro_common.synthetic_rivers, metres in EPSG:3035)
    rv = hc.synthetic_rivers()
    plants = pd.DataFrame({"id": ["A", "B", "C", "D"], "name": list("ABCD"), "installed_capacity_MW": [100, 50, 30, 80],
                           "type": ["HROR", "HDAM", "HROR", "HPHS"], "country_code": ["SE"] * 4,
                           "lat": [0.0] * 4, "lon": [0.0] * 4, "dam_height_m": [None] * 4,
                           "avg_annual_generation_GWh": [500, None, None, None]})
    pts = [Point(1000, 60), Point(5040, 300), Point(8000, 3000), Point(8000, 20)]   # side stream, tributary, none, main
    s = snap_plants(plants, pts, rv)
    assert list(s.hyriv_id[[0, 1, 3]].astype(int)) == [1, 3, 1] and pd.isna(s.hyriv_id[2])
    t = select_candidates(s, n=1, min_mw=10)
    assert list(t[t.is_candidate].id) == ["A"]                        # 450 m3/s beats 60 m3/s; tie A/D broken by MW
    assert t.set_index("id").regulated_low_flow["B"] and not t.set_index("id").regulated_low_flow["A"]
    assert t.set_index("id").drop_reason["C"].startswith("no river") and "pumped storage" in t.set_index("id").snap_flags["D"]
    t2 = select_candidates(s, n=1, min_mw=10, include_ids=["B", "C"])
    assert set(t2[t2.is_candidate].id) == {"A", "B"} and "forced" in t2.set_index("id").snap_flags["B"]   # C has no river
    # per-country top-N on a synthetic table
    rng = range(60)
    syn = pd.DataFrame({"id": [f"P{i}" for i in rng], "name": "x", "type": "HROR",
                        "country_code": ["SE" if i < 45 else "NO" for i in rng],
                        "installed_capacity_MW": [5 if i % 10 == 0 else 50 for i in rng],
                        "Q_mean_hr": [10.0 if i % 7 == 0 else 20.0 + i for i in rng],
                        "hyriv_id": [None if i == 44 else i for i in rng], "snap_flags": "",
                        "avg_annual_generation_GWh": None})
    t = select_candidates(syn, n=15, min_mw=10)
    for cc, g in t.groupby("country_code"):
        ok = g[g.drop_reason.isin(["", "not in top 15 of country"])]
        exp = set(ok.sort_values("Q_mean_hr", ascending=False).head(15).id)
        assert set(g[g.is_candidate].id) == exp, cc
        assert not g[g.is_candidate].Q_mean_hr.lt(20).any() and not g[g.is_candidate].installed_capacity_MW.lt(10).any()
    assert (t.country_code == "NO").sum() == 15 and t[t.country_code == "NO"].is_candidate.sum() < 15   # fewer -> what it has
    assert not t.set_index("id").is_candidate["P44"]
    # proxy formula
    w, qp = proxy(pd.Series([100.0]))
    assert abs(w[0] - 40) < 1e-9 and abs(qp[0] - 2.0) < 1e-9
    print("06 selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--countries", nargs="+", default=["SE"], help="JRC country codes (UK, EL, ...) or ALL")
    ap.add_argument("--min-mw", type=float, default=10.0)
    ap.add_argument("--candidates-per-country", type=int, default=40)
    ap.add_argument("--q-min", type=float, default=hc.Q_MIN)
    ap.add_argument("--far-snap-m", type=float, default=hc.FAR_SNAP_M,
                    help="tier-2 snap radius for rivers >= q-min, flagged; 0 = off")
    ap.add_argument("--include-ids", nargs="*", default=[], help="force these plants into candidates (flagged)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    run([c.upper() for c in a.countries], a.min_mw, a.candidates_per_country, a.q_min, a.include_ids, a.far_snap_m)


if __name__ == "__main__":
    main()
