"""Stage-0 screen of the large European plants with GloFAS river discharge (Copernicus). Run on a Mac with access.

    pip install cdsapi xarray netCDF4 pandas numpy
    python3 docs/europe/glofas_screen.py --years 2019 2020 2021 2022 2023          # download + extract + screen
    python3 docs/europe/glofas_screen.py --selftest                                 # extraction test, no download

Before the first run (only the account owner can do this):
  1. Create an account at https://ewds.climate.copernicus.eu and accept the licence of the dataset
     "River discharge and related historical data from the Global Flood Awareness System" (cems-glofas-historical).
  2. Put the API key from your profile in ~/.cdsapirc:
         url: https://ewds.climate.copernicus.eu/api
         key: <your key>
  NOT VERIFIED: the request keywords below were not tested against the live service (it is not reachable from the
  machine this was written on). If the request is refused, open the dataset's download form, choose the same options,
  copy its "API request" and paste its dictionary into REQUEST below.

What it does, per year: downloads daily discharge over Europe (about 1 GB a year at 0.05 deg), keeps a 5 x 5 cell
window (about 25 km) around each plant of docs/site_pages/europe_plants.json, deletes the big file. Then it picks, for
each plant, the window cell with the largest mean flow (the main river near the plant point: a proxy for snapping to
the river, since JRC points are not outlets), and writes docs/europe/europe_flows.csv:
    id, country, type, MW, cell_lat, cell_lon, Q50_m3s, Q95_m3s, W_max_m (Q50 / 6.5), share_days_Q_ge_65,
    window_max_over_second (how clearly one river dominates the window; near 1 = two similar rivers, check by hand)
The thresholds are the same as 02_screen.py: depth 5 m x velocity 1.3 m/s = 6.5 m2/s; 65 m3/s through a 10 m zone.
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PLANTS = os.path.join(ROOT, "docs", "site_pages", "europe_plants.json")
AREA = [72, -11, 35, 32]                      # N, W, S, E
HALF = 2                                      # window half-width in cells: 5 x 5
H_MIN, U_MIN, ZONE_W = 5.0, 1.3, 10.0

REQUEST = {
    "system_version": ["version_4_0"],
    "hydrological_model": ["lisflood"],
    "product_type": ["consolidated"],
    "variable": ["river_discharge_in_the_last_24_hours"],
    "hmonth": [f"{m:02d}" for m in range(1, 13)],
    "hday": [f"{d:02d}" for d in range(1, 32)],
    "data_format": "netcdf",
    "download_format": "unarchived",
    "area": AREA,
}


def windows(da, plants):
    """da: DataArray (time, latitude, longitude). Returns {id: array (time, 5, 5)} and the cell coordinates."""
    lat, lon = da["latitude"].values, da["longitude"].values
    out, coords = {}, {}
    for p in plants:
        i = int(np.abs(lat - p["lat"]).argmin())
        j = int(np.abs(lon - p["lon"]).argmin())
        i0, i1, j0, j1 = max(i - HALF, 0), min(i + HALF + 1, len(lat)), max(j - HALF, 0), min(j + HALF + 1, len(lon))
        out[p["id"]] = da.values[:, i0:i1, j0:j1]
        coords[p["id"]] = (lat[i0:i1], lon[j0:j1])
    return out, coords


def screen(series_by_plant, coords, plants):
    rows = []
    for p in plants:
        w = series_by_plant.get(p["id"])
        if w is None or w.size == 0:
            continue
        mean = np.nanmean(w, axis=0)
        flat = np.sort(mean[np.isfinite(mean)].ravel())[::-1]
        k = np.unravel_index(np.nanargmax(mean), mean.shape)
        q = w[:, k[0], k[1]]
        q = q[np.isfinite(q)]
        if q.size == 0:
            continue
        q50, q95 = float(np.quantile(q, 0.5)), float(np.quantile(q, 0.05))      # Q95 = exceeded 95 % of the time
        rows.append({
            "id": p["id"], "country": p["country"], "type": p["type"], "MW": p["MW"],
            "cell_lat": float(coords[p["id"]][0][k[0]]), "cell_lon": float(coords[p["id"]][1][k[1]]),
            "Q50_m3s": round(q50, 1), "Q95_m3s": round(q95, 1), "W_max_m": round(q50 / (H_MIN * U_MIN), 1),
            "share_days_Q_ge_65": round(float((q >= H_MIN * U_MIN * ZONE_W).mean()), 3),
            "window_max_over_second": round(float(flat[0] / flat[1]), 2) if flat.size > 1 and flat[1] > 0 else None,
            "n_days": int(q.size),
        })
    return pd.DataFrame(rows)


def selftest():
    """Synthetic grid: a river of known flow passes two cells from each plant; a tributary of 10 % sits nearby."""
    import xarray as xr
    rng = np.random.default_rng(0)
    lat = np.arange(60.0, 59.0, -0.05)
    lon = np.arange(15.0, 16.0, 0.05)
    t = pd.date_range("2020-01-01", periods=400)
    base = np.zeros((len(t), len(lat), len(lon)))
    flow = 200 + 150 * np.sin(np.arange(len(t)) / 58.0) + rng.normal(0, 5, len(t))
    base[:, 10, :] = flow[:, None]                 # main river along row 10
    base[:, :, 3] = 0.1 * flow[:, None]            # tributary along column 3
    da = xr.DataArray(base, coords={"time": t, "latitude": lat, "longitude": lon}, dims=("time", "latitude", "longitude"))
    plants = [{"id": "P1", "country": "XX", "type": "dam", "MW": 100, "lat": lat[8], "lon": lon[12]},
              {"id": "P2", "country": "XX", "type": "dam", "MW": 100, "lat": lat[12], "lon": lon[4]}]
    w, c = windows(da, plants)
    df = screen(w, c, plants)
    ok = True
    for _, r in df.iterrows():
        good = abs(r.cell_lat - lat[10]) < 1e-9 and abs(r.Q50_m3s - round(float(np.quantile(flow, 0.5)), 1)) < 0.11 \
            and abs(r.Q95_m3s - round(float(np.quantile(flow, 0.05)), 1)) < 0.11
        print(f"{'PASS' if good else 'FAIL'}  {r.id}: snapped to the main river two cells away; Q50 {r.Q50_m3s}, Q95 {r.Q95_m3s}, "
              f"dominance {r.window_max_over_second}")
        ok &= bool(good)
    exp = round(float((flow >= 65).mean()), 3)
    good = abs(df.share_days_Q_ge_65.iloc[0] - exp) < 1e-9
    print(f"{'PASS' if good else 'FAIL'}  share of days >= 65 m3/s: {df.share_days_Q_ge_65.iloc[0]} (expected {exp})")
    ok &= good
    print("selftest", "passed" if ok else "FAILED")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="*", default=["2019", "2020", "2021", "2022", "2023"])
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    import cdsapi
    import xarray as xr
    plants = [p for p in json.load(open(PLANTS, encoding="utf-8"))["rows"] if p["lat"] is not None and p["lon"] is not None]
    client = cdsapi.Client()
    parts = {}
    coords = None
    for y in a.years:
        nc = os.path.join(HERE, f"glofas_{y}.nc")
        if not os.path.exists(nc):
            print(f"downloading {y} (about 1 GB)...")
            client.retrieve("cems-glofas-historical", dict(REQUEST, hyear=[y]), nc)
        ds = xr.open_dataset(nc)
        var = [v for v in ds.data_vars][0]
        da = ds[var].rename({k: v for k, v in {"valid_time": "time", "lat": "latitude", "lon": "longitude"}.items() if k in ds[var].dims})
        w, coords = windows(da, plants)
        for k, v in w.items():
            parts.setdefault(k, []).append(v)
        ds.close()
        os.remove(nc)                                     # keep only the windows
        print(f"{y}: windows kept for {len(w)} plants")
    series = {k: np.concatenate(v, axis=0) for k, v in parts.items()}
    df = screen(series, coords, plants)
    out = os.path.join(HERE, "europe_flows.csv")
    df.to_csv(out, index=False)
    print(f"{len(df)} plants -> {out}")
    print(df.groupby("country")[["Q50_m3s", "W_max_m", "share_days_Q_ge_65"]].median().round(2).to_string())


if __name__ == "__main__":
    main()
