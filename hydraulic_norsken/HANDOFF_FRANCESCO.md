# Handoff for Francesco: Marcial's Fixathon work, 5 Dec

Branch `marcial/fixathon-dec5`. Two kinds of change are in it:

1. **The repo's own files** (`auto/`, `cache/`, `sites/`, scripts at the top level): the uncommitted work from Marcial's
   local fork, copied as it was on his machine at 14:20. This includes Olidan (`sites/H517`) with one new evidence entry:
   documented water levels from the Trafikverket lock permit (Slussar i Trollhätte kanal, annex B, 2025, Table 3).
2. **`hydraulic_norsken/`**: Marcial's working folder. Large site folders (`sites/`, `demo/`), downloads (`cache/`),
   zips, bundles and any file over 5 MB were left out.

## Where things are

| Path | What |
|---|---|
| `hydraulic_norsken/PLAN.md`, `BLOCKS_3_5.md`, `VERIFICATION.md` | team plan, blocks 3 to 5, verification log |
| `hydraulic_norsken/18_agent_findings.py` | agent layers: widen, narrow, stress-test, scale |
| `hydraulic_norsken/depth_agent_demo/` | Olidan with the documented depth (copies; `caseL`, `caseLD`, README) |
| `hydraulic_norsken/map_block/` | `geo_map.py` (km projection, basemap) and `tm.js`: the map logic, meant to become an EasyPlotter node |
| `hydraulic_norsken/video_easyplotter/` | CSVs and three EasyPlotter recipes for the video (map, Olidan, next measurement) |
| `hydraulic_norsken/slides_figures/easyplotter/` | the four slide figures, drawn by EasyPlotter itself |
| `hydraulic_norsken/easyplotter_driver/` | the scripts that drew them (see below) |

## Results to know

- Sweden: 147 plants, 130 on a river, 107 pass stage A, 30 run through the twin: 22 unsuitable, 8 uncertain, 0 suitable.
  77 stage A candidates are not yet run through the twin.
- The 8 are uncertain because depth at low water is assumed (3 / 5 / 8 m priors). Changing the prior moves P by up to 0.28;
  10 to 20 % model error moves it by 0.03 at most. Even the deepest prior gives at most 0.68 (Krångede), below the 0.8 for "suitable".
- Olidan is the agent example: 0.08 on open data (river assumed free-flowing) to 0.37 with the documented regulated levels.
  With the planned 6.3 m fairway it reaches 0.97, but that channel is not built and a turbine cannot sit in a fairway,
  so it is a scenario only. The agent step was run by hand.

## EasyPlotter driver

`easyplotter_driver/drive2.py` opens the EasyPlotter web app (`npm run webapp`, port 8000) in headless Chrome
(Playwright), sends command transactions to `/api/application-transactions` from inside the page (the API needs the
session header `x-easyplotter-session`), waits for each, and screenshots the plot. `build_plans.py` writes the plans.
Plans and CSV paths point at `/home/claude/hn/`: change `D` in `build_plans.py` to where the CSVs are.

```
python3 build_plans.py
python3 drive2.py plan2_map.json out_map     # also plan2_funnel, plan2_olidan, plan6_twin
```

## EasyPlotter issues found while doing this (worth fixing)

1. **Line series join across gaps.** NaN rows in a CSV are not breaks in a line, even with `connectGaps: false`
   (the viewport LOD in `plotty_lod.py` keeps finite points only). The coastline was drawn as dense dots instead.
2. **`plotty.plot.set-labels` has no visible effect** on the title or axis titles. Axis titles come from column names,
   so the CSVs use readable column names ("East (km)", "P(qualifying zone)").
3. **`plotty.subplots.rename` changes every legend entry** to the subplot title. Not used; titles go on the slides.
4. **Categorical axes show every other label** once there are more than about 6 categories, and a bar series with
   12 categories draws only 2 wide bars. The top-12 chart uses ranked dots with a text annotation per site.
5. **`plotty.export.image`** draws points in the wrong place (y offset) and then fails the output contract
   (`$.path`, `$.subplotCount` undefined). Figures are screenshots of the plot tile.
6. **Column names with trailing spaces** are trimmed, so two series cannot use `"P"` and `"P "` from one file.
7. **Empty CSV columns** (all values missing) are dropped, and a later series then fails with "Column not found".
8. No **equal-aspect** option for maps; the map gets its shape from a tall viewport.
9. No **hatched fill** or **per-bar colour** in one bar series (one series per colour works).

## Open items

- Run the 77 remaining stage A candidates through the twin.
- Put the map logic (`map_block/`) into EasyPlotter as a node.
- The `hydrokineticScreen` node in EasyPlotter uses simpler physics than the twin; align or label it.
- Agents into the loop automatically (today the Olidan step was manual).
