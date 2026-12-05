# EasyPlotter block: net-energy figures for slAIdes

Written 2026-12-04, 21:45. Owner: `docs/net_energy/`. Uses MamasBrain1 as pinned (`../MamasBrain1`) and changes
nothing in it.

Four figures go from our verified numbers to slAIdes native charts through the MamasBrain1 coupling. Each one keeps
an EasyPlotter recipe ID and a data fingerprint.

```
make_figures.py ──> data/*.csv + figures.json
build_block.mjs ──> recipes/<id>.json                 (EasyPlotter recipe: open/replay in EasyPlotter)
                └─> payloads/<id>.slaides-chart.json  (what "Copy slAIdes chart" puts on the clipboard)
                └─> block_report.json                 (checks below, per figure)
```

## Run

```bash
python3 docs/net_energy/easyplotter/make_figures.py
node docs/net_energy/easyplotter/build_block.mjs            # on the Mac, with MamasBrain1's own node_modules
```

On Claude's Linux shell, MamasBrain1's esbuild binary is the macOS build. One zod file there could not be read
(the error was "resource deadlock avoided", probably a file that iCloud has evicted from the Desktop). Both were
replaced by the same packages installed in a scratch folder outside your files:
`ESBUILD_DIR=<dir with esbuild 0.25> ZOD_DIR=<dir with zod 3.25.76> node ...`.

## What is checked (4 of 4 pass, run 2026-12-04 about 21:43, Node 22.23.5)

| Check | Code used | Result |
|---|---|---|
| Recipe structure | EasyPlotter `validateEasyPlotterRecipe` | valid, all 4 |
| Every command exists, and its input matches the published schema | EasyPlotter `docs/reference/application-commands.json`, Ajv | 0 issues |
| Native-chart export | EasyPlotter `chartSpecFromPlotty` + `buildSlaidesChartPayload` (the code behind **Copy slAIdes chart**) | line 101 rows, line 17 rows (secondary y), bar 9 categories, line 7 rows (log y) |
| slAIdes reads it as a paste does | slAIdes `importEasyplotterChart`, with its real `nativeChartSchema` and `elementCitationSchema` | ok, all 4 |
| Provenance survives | content hash on import = payload hash; tag `easyplotter-recipe:<id>` on the element | yes, all 4 |

**Not checked:**
- The recipes were not replayed in the EasyPlotter app. The series IDs assume that `plotty.series.create` numbers
  new series 2, 3 and so on.
- The command schemas come from the generated reference doc, which could lag the code.
- slAIdes' `buildElement` (`deckOps`) was replaced by a stub that returns its validated input, because it pulls
  in the whole editor.
- Nothing was pasted into a real deck: this session has no slAIdes MCP.

## Into a deck

- **Paste:** open a payload, copy the whole JSON, then press Cmd/Ctrl+V on a slide in the slAIdes editor (not in a
  text box).
- **slAIdes MCP** (another session that has it):
  - `create_chart`: pass `createChartArguments` and add `deckId`.
  - `set_element_citation`: pass `citation` and add `deckId`, `slide` and `element`.

| Slide | Payload | Takeaway on the slide |
|---|---|---|
| 1 | `hn-f3-staircase` | Every screened main-stem plant discharges into the next reservoir: tailwater within 0.5 m of its level |
| 2 | `hn-f2-pool-control` | With a reservoir below, 92 to 99 % of a rise 1 km downstream reaches the plant, and the water slows |
| 3 | `hn-f1-loss-over-gain` | Plant loss over turbine gain stays above 1 for kilometres; the measured rotor sits near our assumption |
| 4 | `hn-f4-detectability` | A plant's tailwater gauge can see it: about 10 on/off pairs for a 5 % array at 3 mm gauge noise |

Every number in these figures comes from `docs/net_energy/verify_*.py`. Each figure's source is in `figures.json`
and in the recipe description.
