# Handoff: what Blocks 1 and 2 must deliver so Blocks 3 to 5 can run on real sites

Blocks 3 to 5 (hydraulic twin, next measurement, ledger) already run end to end on two synthetic sites.
A real site runs as soon as the items below exist in `sites/<id>/`.

## Setup
pip install pandas pyproj requests xlrd
python 01_sites.py --selftest
python 01_sites.py --ids H716 H326 H385 H361 H737 --discharge
python 03_site_inputs.py --ids H716 H326 H385 H361 H737
python 02_screen.py

## Per site

| # | File | Status now | What is still needed |
|---|---|---|---|
| 1 | `site.json` | Written by `01_sites.py` for 17 plants | Add `downstream_control`: `{"""type""": """reservoir""" | """free""" | """unknown""", """level_m""": ..., """source""": ...}`. Set `outlet.lat/lon` to the real tailrace outlet and `outlet.verified` to true. Add `plant.head_m` |
| 2 | `reach.csv` | Missing for every real site | Columns `s_m,width_m,width_sd_m,source`. Six rows at 0, 200, ..., 1000 m downstream of the outlet. Widths as seen at a normal pool level; say which image and date in `source` |
| 3 | `priors.json` | Missing for every real site | Required: `d_mean_m`, `bed_slope`, `Q50_m3s`, and `Q95_m3s` or `q95_ratio`. Each entry has `dist`, parameters, `kind`, `source` |
| 4 | Evidence | Logged on our side | Just send the three files back with their sources filled in |

## Where each prior comes from

| Prior | Source | If nothing is found |
|---|---|---|
| `Q50_m3s`, `Q95_m3s` | `sites/<id>/discharge.csv` (S-HYPE daily, 2010 to 2024) | not applicable |
| `d_mean_m` | Any real depth: owner drawings, water-court permit, SMHI lake depth data if the reach is a reservoir | A wide lognormal marked `assumption` |
| `bed_slope` | Water-surface drop along the reach from the national elevation model | Lognormal around 2e-4, marked `assumption` |
| `downstream_control` | Map: is the reach the head of the next reservoir, and its regulated level | `unknown` |

## Joins to fix before these sites are used

| Site | Symptom | Likely cause |
|---|---|---|
| H482 Krokströmmen | median flow 1 m3/s; implied head 3,776 m | plant point fell in a side-lake subcatchment |
| H3287 Faxälven | given the main river after the confluence (525 m3/s); implied head 25 m against a JRC dam height of 82 m | plant is on the tributary, not the main stem |
| H162 Kilforsen | same series as H361 Lasele | plant flow is not the river flow there; check where its tailrace discharges |
| H402 Stalon | low flow 0 m3/s; implied head 94 m against a JRC dam height of 199 m | series is a bypassed reach, not the turbine flow |
| H395 Korsselbränna | implied head 95 m against a JRC dam height of 20 m | check plant head and which river it draws from |

## Suggested site set

H716 Sollefteå (527 m3/s, mean width up to 81 m), H326 Forsmo, H385 Moforsen, H361 Lasele (about 330 m3/s,
up to 50 m), plus H737 Edsele (171 m3/s, up to 26 m) as a likely-unsuitable contrast.
Kilforsen only after its outlet is located.

## Priority order tonight

1. `reach.csv` for the five sites above (hand-measured widths; nothing else can replace it).
2. `downstream_control` and the verified outlet in `site.json`.
3. `d_mean_m` and `bed_slope`, even as marked assumptions.
4. Only if time allows: hourly flow, to replace the daily `Q50_m3s`.
