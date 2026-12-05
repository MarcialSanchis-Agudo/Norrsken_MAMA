"""Large European hydropower plants for the 'scaling to Europe' section. Read only.

Run from the repository root:   python3 docs/site_pages/build_europe.py
Writes docs/site_pages/europe_plants.json as {rows, meta}: one row per JRC plant of at least 50 MW
(id, name, country, type, MW, lat, lon, dam height, annual GWh). Source: jrc-hydro-power-plant-database.csv
in the repository (JRC hydro-power plant database). No flow data: that needs a European discharge source.
"""
import datetime as dt
import json
import math
import os

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
d = pd.read_csv(os.path.join(ROOT, "jrc-hydro-power-plant-database.csv"))
big = d[d.installed_capacity_MW >= 50].copy()
TYPE = {"HDAM": "dam", "HROR": "run_of_river", "HPHS": "pumped_storage"}


def clean(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else v


rows = [{
    "id": r.id, "name": str(r.name)[:60], "country": r.country_code, "type": TYPE.get(r.type, r.type),
    "MW": clean(float(r.installed_capacity_MW)), "lat": clean(float(r.lat)), "lon": clean(float(r.lon)),
    "dam_height_m": clean(float(r.dam_height_m)) if pd.notna(r.dam_height_m) else None,
    "annual_GWh": clean(float(r.avg_annual_generation_GWh)) if pd.notna(r.avg_annual_generation_GWh) else None,
} for r in big.itertuples()]
here = os.path.abspath(__file__)
meta = [
    {"label": "build_europe.py", "value": open(here, encoding="utf-8").read(), "type": "code", "lang": "python"},
    {"label": "Input", "value": "jrc-hydro-power-plant-database.csv (4,264 plants, 30 countries); filter: installed capacity >= 50 MW"},
    {"label": "Built", "value": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
]
out = os.path.join(os.path.dirname(here), "europe_plants.json")
json.dump({"rows": rows, "meta": meta}, open(out, "w", encoding="utf-8"), ensure_ascii=False)
print(len(rows), "plants ->", out, f"({os.path.getsize(out)} bytes)")
print(big.groupby("country_code").size().sort_values(ascending=False).head(12).to_string())
print(big.type.map(TYPE).value_counts().to_string())
