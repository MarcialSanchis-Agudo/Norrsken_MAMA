#!/usr/bin/env python3
"""Block 1 starter: JRC plants -> SMHI S-HYPE subcatchment -> daily discharge (Sweden only).

Usage (needs normal internet; SMHI is not reachable from some sandboxes):
  pip install pandas pyproj requests xlrd
  python 01_sites.py --selftest                                    # offline checks
  python 01_sites.py --river "Ångermanälven" --min-mw 50           # site table only
  python 01_sites.py --ids H716 H326 H385 H361 H737 --discharge    # + daily discharge and flow statistics

Output: sites/sites.csv and, per plant, sites/<id>/site.json (+ shype_<subid>.xls, discharge.csv with --discharge).
Every value carries its source; nothing here is an observation of depth or velocity.
"""
import argparse, json, pathlib, sys, time, unicodedata
import pandas as pd
from pyproj import Transformer

JRC_URL = "https://raw.githubusercontent.com/energy-modelling-toolkit/hydro-power-database/master/data/jrc-hydro-power-plant-database.csv"
SMHI = "https://vattenwebb.smhi.se"
TO_SWEREF = Transformer.from_crs("EPSG:4326", "EPSG:3006", always_xy=True)  # lon,lat -> SWEREF 99 TM
G, RHO = 9.81, 1000.0
SWEDEN_BBOX = (55.0, 69.2, 10.5, 24.3)  # lat_min, lat_max, lon_min, lon_max (coarse guard)
YEARS = (2010, 2024)                    # discharge period agreed in the handoff
JUMP = 2.0                              # area ratio between consecutive steps that triggers a map check


def nfc(s):
    return unicodedata.normalize("NFC", s).strip().casefold() if isinstance(s, str) else s


def load_jrc(cache="jrc-hydro-power-plant-database.csv"):
    p = pathlib.Path(cache)
    if not p.exists():
        import requests
        r = requests.get(JRC_URL, timeout=60)
        r.raise_for_status()
        p.write_bytes(r.content)
    return pd.read_csv(p)


def in_sweden(lat, lon):
    a, b, c, d = SWEDEN_BBOX
    return a <= lat <= b and c <= lon <= d


def sweref(lat, lon):
    x, y = TO_SWEREF.transform(lon, lat)
    return x, y


def pick_mainstem(chain, jump=JUMP):
    """chain: subcatchments from the plant point going downstream, each with up_km2 and area_km2.

    Keeps the subcatchment that contains the point (index 0) unless the NEXT step drains more than
    `jump` times as much, which is the side-stream symptom (point fell in a small lateral catchment).
    It never walks past a second jump, because that is a confluence with another river (the
    Faxälven case). Returns (index, needs_check, alternatives). needs_check is True whenever any
    jump was seen: only a map decides between a side-stream join and a plant on a real tributary.
    """
    tot = [c["up_km2"] + c["area_km2"] for c in chain]
    ratios = [tot[i + 1] / max(tot[i], 1e-9) for i in range(len(tot) - 1)]
    k = 1 if ratios and ratios[0] > jump else 0
    needs_check = any(r > jump for r in ratios)
    alts = [i for i in range(len(chain)) if i != k]
    return k, needs_check, alts


def get_json(s, url, **kw):
    r = s.get(url, timeout=30, **kw)
    r.raise_for_status()
    return r.json()


def smhi_chain(lat, lon, steps=3, session=None):
    import requests
    s = session or requests.Session()
    x, y = sweref(lat, lon)
    a = get_json(s, f"{SMHI}/webservices/features/api/v1/geometries/attributes/intersection",
                 params={"longitude": x, "latitude": y})
    if not a.get("daro"):
        return None, None
    river = (a.get("haro") or [{}])[0].get("name")
    sub, chain = a["daro"][0]["subid"], []
    for _ in range(steps):
        if not sub:
            break
        b = get_json(s, f"{SMHI}/webservices/core/api/v1/data/basin/bySubid/{sub}")
        chain.append({"subid": b["subid"], "name": b.get("name"), "area_km2": b["area"] / 1e6,
                      "up_km2": b["upstreamArea"] / 1e6,
                      "degree_of_regulation": (b.get("regulation") or {}).get("degreeOfRegulation"),
                      "has_lake": b.get("lake") is not None, "down": b.get("mainDown")})
        sub = b.get("mainDown")
    return river, chain


def fetch_discharge(subid, outdir, session=None, years=YEARS):
    """Downloads the S-HYPE Excel file (old .xls, ~1 MB) and returns the daily table for `years`.

    Sheet 'Dygnsvärden' holds daily values. Column names were NOT inspected when this was written:
    the code prefers station-corrected total discharge and falls back to total discharge.
    Open one file by hand and check the column it picked (it is written to the source field).
    """
    import requests
    s = session or requests.Session()
    f = pathlib.Path(outdir) / f"shype_{subid}.xls"
    if not f.exists():
        r = s.get(f"{SMHI}/webservices/download/api/v1/excel/land/basin/bySubid/{subid}", timeout=120)
        r.raise_for_status()
        if "excel" not in r.headers.get("content-type", "") or len(r.content) < 10_000:
            raise RuntimeError(f"SMHI did not return an Excel file for subid {subid} "
                               f"({r.headers.get('content-type')}, {len(r.content)} bytes); nothing cached")
        f.write_bytes(r.content)
    raw = pd.read_excel(f, sheet_name="Dygnsvärden", header=None)
    hdr = next((i for i in range(min(20, len(raw)))
                if raw.iloc[i].astype(str).str.contains("vattenföring", case=False).any()), None)
    if hdr is None:
        raise ValueError(f"no header row with 'vattenföring' in the first 20 rows of {f}")
    df = pd.read_excel(f, sheet_name="Dygnsvärden", header=hdr)
    cols = ([c for c in df.columns if "stationskorrigerad" in str(c).lower()] or
            [c for c in df.columns if "total" in str(c).lower() and "vattenf" in str(c).lower()])
    if not cols:
        raise ValueError(f"no discharge column found in {f}; columns: {list(df.columns)}")
    out = pd.DataFrame({"time": pd.to_datetime(df.iloc[:, 0], errors="coerce"),
                        "Q_m3s": pd.to_numeric(df[cols[0]], errors="coerce")}).dropna()
    out = out[out.time.dt.year.between(*years)]
    if out.empty:
        raise ValueError(f"no discharge rows in {years[0]}-{years[1]} in {f}")
    out["kind"] = "model"
    out["source"] = f"SMHI S-HYPE subid {subid}, column '{cols[0]}', {years[0]}-{years[1]}"
    return out


def flow_stats(q):
    """Exceedance convention: Q95 is the flow exceeded 95 % of the time (5th percentile)."""
    return {"Q_mean": float(q.mean()), "Q50": float(q.quantile(0.50)), "Q95_exceeded": float(q.quantile(0.05)),
            "Q05_exceeded": float(q.quantile(0.95)), "n_days": int(q.size)}


def selftest():
    # 1. projection against the value the SMHI page itself computed for Kilforsen (63.549399, 16.712853)
    x, y = sweref(63.549399, 16.712853)
    assert abs(x - 585118.2234527029) < 0.01 and abs(y - 7047943.263681461) < 0.01, (x, y)
    # 2. main-stem rule. Downstream totals never shrink in a real chain.
    side = [dict(up_km2=0, area_km2=30), dict(up_km2=19563, area_km2=27), dict(up_km2=19961, area_km2=26)]
    assert pick_mainstem(side)[:2] == (1, True)            # Kilforsen-like: point in a side catchment
    main = [dict(up_km2=20266, area_km2=50), dict(up_km2=20316, area_km2=51), dict(up_km2=20367, area_km2=18)]
    assert pick_mainstem(main)[:2] == (0, False)           # already on the main stem
    trib = [dict(up_km2=3000, area_km2=20), dict(up_km2=3020, area_km2=15), dict(up_km2=24000, area_km2=40)]
    assert pick_mainstem(trib)[:2] == (0, True)            # Faxälven-like: confluence 2 steps down, stay
    # 3. exceedance convention
    s = pd.Series(range(1, 101), dtype=float)
    st = flow_stats(s)
    assert st["Q95_exceeded"] < st["Q50"] < st["Q05_exceeded"] and (s > st["Q95_exceeded"]).mean() >= 0.94
    # 4. Sweden guard
    assert in_sweden(63.27, 17.20) and not in_sweden(60.39, 5.32)  # Forsmo yes, Bergen no
    print(f"selftest ok: projection residual {abs(x-585118.2234527029):.2e} m, {abs(y-7047943.263681461):.2e} m")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-mw", type=float, default=0)
    ap.add_argument("--river"); ap.add_argument("--ids", nargs="*"); ap.add_argument("--discharge", action="store_true")
    ap.add_argument("--out", default="sites"); ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    import requests
    s = requests.Session()
    d = load_jrc()
    d = d[(d.country_code == "SE") & (d.installed_capacity_MW >= a.min_mw)]   # Sweden only, by design
    if a.ids:
        d = d[d.id.isin(a.ids)]
    out = pathlib.Path(a.out); out.mkdir(exist_ok=True); rows, skipped = [], []
    for r in d.itertuples():
        if not in_sweden(r.lat, r.lon):
            skipped.append((r.id, "JRC point outside Sweden bounding box")); continue
        sd = out / r.id
        prev = json.loads((sd / "site.json").read_text()) if (sd / "site.json").exists() else {}
        po = prev.get("outlet", {})
        lat, lon = (po["lat"], po["lon"]) if po.get("verified") else (r.lat, r.lon)  # verified outlet beats JRC point
        try:
            river, chain = smhi_chain(lat, lon, session=s)
        except Exception as e:  # network or API error: report, keep going
            skipped.append((r.id, f"SMHI lookup failed: {e}")); continue
        if chain is None:
            skipped.append((r.id, "no SMHI subcatchment at JRC point")); continue
        if a.river and nfc(river) != nfc(a.river):
            continue
        k, check, alts = pick_mainstem(chain)
        override = prev.get("shype", {}).get("subid_override")  # set by hand after a map check
        if override:
            ids = [c["subid"] for c in chain]
            if override in ids:
                k = ids.index(override)
            else:
                b = get_json(s, f"{SMHI}/webservices/core/api/v1/data/basin/bySubid/{override}")
                chain.append({"subid": b["subid"], "name": b.get("name"), "area_km2": b["area"] / 1e6,
                              "up_km2": b["upstreamArea"] / 1e6, "degree_of_regulation": None,
                              "has_lake": b.get("lake") is not None, "down": b.get("mainDown")})
                k = len(chain) - 1
            check = False
            alts = [i for i in range(len(chain)) if i != k]
        site = {"id": r.id, "name": r.name, "river": river,
                "plant": {"P_MW": r.installed_capacity_MW, "type": r.type,
                          "dam_height_m": None if pd.isna(r.dam_height_m) else r.dam_height_m,
                          "annual_GWh": None if pd.isna(r.avg_annual_generation_GWh) else r.avg_annual_generation_GWh,
                          "head_m": None, "source": "JRC hydro-power database"},
                "outlet": {"lat": r.lat, "lon": r.lon, "source": "JRC plant point, NOT the tailrace outlet", "verified": False},
                "downstream_control": {"type": "unknown", "level_m": None, "source": None},
                "shype": {"subid": chain[k]["subid"], "upstream_km2": chain[k]["up_km2"] + chain[k]["area_km2"],
                          "point_subid": chain[0]["subid"], "needs_map_check": check,
                          "subid_override": override, "map_check_note": prev.get("shype", {}).get("map_check_note"),
                          "alternatives": [chain[i]["subid"] for i in alts], "chain": chain}}
        sd.mkdir(exist_ok=True)
        if prev:  # keep hand-entered fields
            for key in ("downstream_control",):
                site[key] = prev.get(key, site[key])
            if prev.get("outlet", {}).get("verified"):
                site["outlet"] = prev["outlet"]
            if prev.get("plant", {}).get("head_m") is not None:
                site["plant"]["head_m"] = prev["plant"]["head_m"]; site["plant"]["head_source"] = prev["plant"].get("head_source")
        row = {"id": r.id, "name": r.name[:40], "river": river, "P_MW": r.installed_capacity_MW, "subid": chain[k]["subid"],
               "upstream_km2": round(site["shype"]["upstream_km2"]), "needs_map_check": check}
        if a.discharge:
            try:
                q = fetch_discharge(chain[k]["subid"], sd, s); q.to_csv(sd / "discharge.csv", index=False)
                site["flow"] = flow_stats(q.Q_m3s) | {"kind": "model", "resolution": "daily", "years": list(YEARS)}
                row |= {k2: round(v, 1) for k2, v in site["flow"].items() if k2.startswith("Q")}
            except Exception as e:
                skipped.append((r.id, f"discharge failed: {e}"))
        (sd / "site.json").write_text(json.dumps(site, indent=1, ensure_ascii=False))
        rows.append(row); time.sleep(0.2)
    t = pd.DataFrame(rows); t.to_csv(out / "sites.csv", index=False)
    print(t.to_string(index=False) if len(t) else "no sites written")
    for sid, why in skipped:
        print(f"SKIPPED {sid}: {why}", file=sys.stderr)


if __name__ == "__main__":
    main()
