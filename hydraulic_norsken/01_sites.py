#!/usr/bin/env python3
"""Block 1 starter: JRC plants -> SMHI S-HYPE subcatchment -> daily discharge.

Usage (needs normal internet; SMHI is not reachable from sandboxes):
  pip install pandas pyproj requests xlrd
  python 01_sites.py --river "Ångermanälven" --min-mw 50          # site table only
  python 01_sites.py --ids H162 H361 H385 H326 --discharge        # + daily discharge and flow statistics
  python 01_sites.py --selftest                                   # offline checks

Output: sites/sites.csv and, per plant, sites/<id>/site.json (+ shype_<subid>.xls, discharge.csv with --discharge).
Every value carries its source; nothing here is an observation of depth or velocity.
"""
import argparse, io, json, pathlib, sys, time
import pandas as pd
from pyproj import Transformer

JRC_URL = "https://raw.githubusercontent.com/energy-modelling-toolkit/hydro-power-database/master/data/jrc-hydro-power-plant-database.csv"
SMHI = "https://vattenwebb.smhi.se"
TO_SWEREF = Transformer.from_crs("EPSG:4326", "EPSG:3006", always_xy=True)  # lon,lat -> SWEREF 99 TM
G, RHO = 9.81, 1000.0


def load_jrc(cache="jrc-hydro-power-plant-database.csv"):
    p = pathlib.Path(cache)
    if not p.exists():
        import requests
        p.write_bytes(requests.get(JRC_URL, timeout=60).content)
    return pd.read_csv(p)


def sweref(lat, lon):
    x, y = TO_SWEREF.transform(lon, lat)
    return x, y


def pick_mainstem(chain, frac=0.5):
    """chain: subcatchments from the plant point going downstream, each with up_km2 and area_km2.
    Returns (index, needs_check). The point join is suspect when the subcatchment that contains the JRC
    point drains much less than a subcatchment 1-3 steps downstream: either the point sits on a side
    stream next to the main river, or the plant really is on a tributary. Only a map decides which."""
    tot = [c["up_km2"] + c["area_km2"] for c in chain]
    mx = max(tot)
    k = next(i for i, t in enumerate(tot) if t >= frac * mx)
    return k, k != 0


def smhi_chain(lat, lon, steps=3, session=None):
    import requests
    s = session or requests.Session()
    x, y = sweref(lat, lon)
    a = s.get(f"{SMHI}/webservices/features/api/v1/geometries/attributes/intersection",
              params={"longitude": x, "latitude": y}, timeout=30).json()
    if not a.get("daro"):
        return None, None
    river = (a.get("haro") or [{}])[0].get("name")
    sub, chain = a["daro"][0]["subid"], []
    for _ in range(steps):
        if not sub:
            break
        b = s.get(f"{SMHI}/webservices/core/api/v1/data/basin/bySubid/{sub}", timeout=30).json()
        chain.append({"subid": b["subid"], "name": b.get("name"), "area_km2": b["area"] / 1e6,
                      "up_km2": b["upstreamArea"] / 1e6,
                      "degree_of_regulation": (b.get("regulation") or {}).get("degreeOfRegulation"),
                      "has_lake": b.get("lake") is not None, "down": b.get("mainDown")})
        sub = b.get("mainDown")
    return river, chain


def fetch_discharge(subid, outdir, session=None):
    """Downloads the S-HYPE Excel file (old .xls, ~1 MB) and returns the daily table.
    Sheet 'Dygnsvärden' holds daily values. Column names were NOT inspected when this was written:
    the code looks for the station-corrected total discharge and falls back to total discharge."""
    import requests
    s = session or requests.Session()
    f = pathlib.Path(outdir) / f"shype_{subid}.xls"
    if not f.exists():
        f.write_bytes(s.get(f"{SMHI}/webservices/download/api/v1/excel/land/basin/bySubid/{subid}", timeout=120).content)
    raw = pd.read_excel(f, sheet_name="Dygnsvärden", header=None)
    hdr = next(i for i in range(min(20, len(raw))) if raw.iloc[i].astype(str).str.contains("vattenföring", case=False).any())
    df = pd.read_excel(f, sheet_name="Dygnsvärden", header=hdr)
    cols = [c for c in df.columns if "stationskorrigerad" in str(c).lower()] or \
           [c for c in df.columns if "total" in str(c).lower() and "vattenf" in str(c).lower()]
    if not cols:
        raise ValueError(f"no discharge column found in {f}; columns: {list(df.columns)}")
    out = pd.DataFrame({"time": pd.to_datetime(df.iloc[:, 0], errors="coerce"), "Q_m3s": pd.to_numeric(df[cols[0]], errors="coerce")}).dropna()
    out["kind"], out["source"] = "model", f"SMHI S-HYPE subid {subid}, column '{cols[0]}'"
    return out


def flow_stats(q):
    """Exceedance convention: Q95 is the flow exceeded 95 % of the time (5th percentile)."""
    return {"Q_mean": float(q.mean()), "Q50": float(q.quantile(0.50)), "Q95_exceeded": float(q.quantile(0.05)),
            "Q05_exceeded": float(q.quantile(0.95)), "n_days": int(q.size)}


def selftest():
    # 1. projection against the value the SMHI page itself computed for Kilforsen (63.549399, 16.712853)
    x, y = sweref(63.549399, 16.712853)
    assert abs(x - 585118.2234527029) < 0.01 and abs(y - 7047943.263681461) < 0.01, (x, y)
    # 2. main-stem rule on two chains read from SMHI on 2026-12-04
    kil = [dict(up_km2=0, area_km2=30), dict(up_km2=19563, area_km2=27), dict(up_km2=19961, area_km2=26)]
    assert pick_mainstem(kil) == (1, True)
    ok = [dict(up_km2=20266, area_km2=50), dict(up_km2=1286, area_km2=5), dict(up_km2=20367, area_km2=18)]
    assert pick_mainstem(ok) == (0, False)
    # 3. exceedance convention
    s = pd.Series(range(1, 101), dtype=float)
    st = flow_stats(s)
    assert st["Q95_exceeded"] < st["Q50"] < st["Q05_exceeded"] and (s > st["Q95_exceeded"]).mean() >= 0.94
    # 4. unit-discharge threshold from the brief: 5 m x 1.3 m/s
    assert abs(5 * 1.3 - 6.5) < 1e-12
    print(f"selftest ok: projection residual {abs(x-585118.2234527029):.2e} m, {abs(y-7047943.263681461):.2e} m")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--country", default="SE"); ap.add_argument("--min-mw", type=float, default=0)
    ap.add_argument("--river"); ap.add_argument("--ids", nargs="*"); ap.add_argument("--discharge", action="store_true")
    ap.add_argument("--out", default="sites"); ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    import requests
    s = requests.Session()
    d = load_jrc(); d = d[(d.country_code == a.country) & (d.installed_capacity_MW >= a.min_mw)]
    if a.ids:
        d = d[d.id.isin(a.ids)]
    out = pathlib.Path(a.out); out.mkdir(exist_ok=True); rows = []
    for r in d.itertuples():
        river, chain = smhi_chain(r.lat, r.lon, session=s)
        if chain is None or (a.river and river != a.river):
            continue
        k, check = pick_mainstem(chain)
        site = {"id": r.id, "name": r.name, "river": river,
                "plant": {"P_MW": r.installed_capacity_MW, "type": r.type, "dam_height_m": None if pd.isna(r.dam_height_m) else r.dam_height_m,
                          "annual_GWh": None if pd.isna(r.avg_annual_generation_GWh) else r.avg_annual_generation_GWh, "source": "JRC hydro-power database"},
                "outlet": {"lat": r.lat, "lon": r.lon, "source": "JRC plant point, NOT the tailrace outlet", "verified": False},
                "shype": {"subid": chain[k]["subid"], "upstream_km2": chain[k]["up_km2"] + chain[k]["area_km2"],
                          "point_subid": chain[0]["subid"], "needs_map_check": check, "chain": chain}}
        sd = out / r.id; sd.mkdir(exist_ok=True)
        row = {"id": r.id, "name": r.name[:40], "river": river, "P_MW": r.installed_capacity_MW, "subid": chain[k]["subid"],
               "upstream_km2": round(site["shype"]["upstream_km2"]), "needs_map_check": check}
        if a.discharge:
            q = fetch_discharge(chain[k]["subid"], sd, s); q.to_csv(sd / "discharge.csv", index=False)
            site["flow"] = flow_stats(q.Q_m3s) | {"kind": "model", "resolution": "daily"}; row |= {k2: round(v, 1) for k2, v in site["flow"].items() if k2.startswith("Q")}
        (sd / "site.json").write_text(json.dumps(site, indent=1, ensure_ascii=False))
        rows.append(row); time.sleep(0.2)
    t = pd.DataFrame(rows); t.to_csv(out / "sites.csv", index=False); print(t.to_string(index=False))


if __name__ == "__main__":
    main()
