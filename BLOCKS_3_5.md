# Blocks 3 to 5: how to run them

Written 2026-12-04. Follows the file contract in `PLAN.md`. Checks and residuals are in `VERIFICATION.md`.

## Setup

```bash
pip install -r requirements-blocks-3-5.txt   # numpy, scipy, pandas, pyarrow, sympy
node --version                       # 20 or later; the ledger has no npm dependencies
```

## One site, end to end

```bash
python3 tools/make_synthetic_site.py                     # writes sites/synthetic_rect and sites/synthetic_pool
node ledger/ledger.mjs run --site synthetic_pool   # runs Block 3, then Block 4, each through the ledger
node ledger/ledger.mjs status --site synthetic_pool
node ledger/ledger.mjs check --site synthetic_pool # must say "ledger invariants hold"
```

The blocks can also be run directly: `python3 12_hydraulic_twin.py --site <id>` then `python3 13_next_measurement.py --site <id>`.
One site takes about 30 s at 100,000 draws.

For a real site, Blocks 1 and 2 write `site.json`, `reach.csv` and `priors.json` into `sites/<id>/` and append one
evidence entry per input (`input.site`, `input.reach`, `input.flow_regime`, `input.priors`) with
`hk.contract.append_evidence`. After that the same four commands apply.

## What each block writes

| Block | Command | Writes |
|---|---|---|
| 3 | `12_hydraulic_twin.py` | `samples.parquet`; `result.json` (p_suitable, class, per-criterion p and status, `net_energy_flag`, `zone_location`); evidence for the three criteria, the class and the net-energy flag |
| 4 | `13_next_measurement.py` | `result.json`: `next_measurements`, `measurement_pairs`, `information`; evidence for `next_measurement` |
| 5 | `ledger/ledger.mjs` | `ledger.json` (a derived view for the demo page); evidence when a measurement is recorded |

## A real site before its geometry is measured

```bash
python3 tools/provisional_site.py --site H716            # flow from discharge.csv; width, depth, slope, control assumed
node ledger/ledger.mjs run --site H716             # twin, next measurement, scenarios
node ledger/ledger.mjs check --site H716
```

`tools/provisional_site.py` never overwrites `reach.csv` or `priors.json`, and labels every assumed input. When
`reach_from_osm.py` or `03_bridge.py` writes the real files, delete nothing: the inputs change, the ledger reopens
the results, and `run` recomputes them.

## Trying the open conditions

`15_scenarios.py` recomputes the class on the same draws while changing one condition at a time: pool or free
outfall, lower conveyance, zones near the outlet ignored, the zone turned. It writes `sites/<id>/scenarios.json`
(`class_is_robust` says whether the class survives all of them). Add a row to `SCENARIOS` to try another option;
the ledger runs it as the `scenario_runner` agent.

## Class and net energy (decided in review, 2026-12-04)

The class rests on the three criteria of the SeaPattern brief only: `suitable` = a 10 m by 20 m zone exists with
depth of at least 5 m at low water and velocity above 1.3 m/s at median flow. `p_suitable` equals the zone
criterion's probability, and `ledger.mjs check` reports a violation if it does not.

Net energy is reported beside the class as `net_energy_flag` (status `net_gain`, `net_loss`, `uncertain` or
`not_assessed`; evidence key `flag.net_energy`). It is flagged `hypothesis` and never enters the class. This replaces
the "fourth criterion" wording in `PLAN.md`.

Results go stale when the model code changes as well as when inputs change: the state version now covers
`hk/section.py`, `hk/backwater.py`, `hk/montecarlo.py`, `hk/nextmeas.py`, `12_hydraulic_twin.py`, `13_next_measurement.py` and
`measurement_catalogue.json`. After any edit to those, `ledger.mjs run --site <id>` recomputes.

## All real sites at once (Block 1 stage B to Blocks 3 to 5)

Block 1 writes its candidate data to `auto/stage_b/<id>/`. Until its own stage C writes `sites/<id>/`, the bridge
assembles the two files Block 3 needs and the batch driver runs every ready site:

```bash
python 10_bridge_stage_b.py --all        # sites/<id>/reach.csv and priors.json from auto/stage_b/<id>/
python 14_run_sites.py --all --jobs 2      # ingest, Block 3, Block 4, ledger check -> sites/summary.csv
python 17_low_water_sensitivity.py       # sites/low_water_sensitivity.csv
```

The bridge never edits `site.json`, never overwrites a file it did not write, skips sites whose `reach.csv` has
missing widths, and marks every value it writes with `auto:`. The depth prior is an assumption (lognormal, median
5 m, factor 2), so every class from this route is provisional.

Result on 2026-12-05 (Sweden, 30 of 40 candidates, 100,000 draws each): 7 uncertain, 23 unsuitable, none suitable.
`17_low_water_sensitivity.py` reruns each site with the most favourable low-water state (low-water flow = median
flow, no pool drawdown): 20 sites are unsuitable in both runs, 5 change class (H202 and H305 to suitable; H1526,
H716 and H517 to uncertain).

## Limitations to state with any result

1. **Near field.** The solver is gradually varied flow from s = 0. The outlet jet in the first stretch is not
   modelled, and that is where 1.3 m/s is most likely met. `result.json` reports where zones fall
   (`zone_location`). Synthetic pool site: 97.7 % of draws with a zone have one starting within 100 m of the outlet
   (median start 0 m), and 1.0 % have a zone only beyond 500 m. Synthetic rectangular site: uniform flow, so a zone
   exists along the whole reach or nowhere.
2. **Width error.** One multiplier (`w_scale`) scales every station, so width errors are fully correlated along the
   reach.
3. **Daily flow.** "At least 50 % of the time" uses the median of daily flow. Hourly operation is not represented.
4. **Conveyance form.** With a free outfall the twin's mean velocity is 4.8 to 8.2 % higher than EPA SWMM's for the
   same channel (`verify_external.py`), enough to straddle 1.3 m/s. With a pool setting the level the difference
   is 0.3 %.
5. **Net energy** is a 1D hypothesis, shown as a flag.
6. **Regulated low water.** Block 1 flags 26 of the 30 Swedish sites as `regulated_low_flow` (storage dam, or a
   reservoir downstream): the low-water level there is set by operation, not by the modelled Q95. Block 3 still
   uses Q95 and a low pool level for the depth test, so read the class together with
   `sites/low_water_sensitivity.csv`. A level record from the operator settles it.
7. **Duplicate plant entries.** H1669 Sils and H805 Kattstrupeforsen are 65 m apart in the JRC table and share
   one reach, so they are one site counted twice.

## Inputs Block 3 expects in `priors.json`

Required: `d_mean_m`, `bed_slope`, `Q50_m3s`, and `q95_ratio` or `Q95_m3s`.
Optional, with defaults recorded in `result.json` under `inputs_defaulted`: `n_manning` (uniform 0.025 to 0.040),
`shape_r` (uniform 0.2 to 0.7), `w_scale` (from `width_sd_m`), `pool_offset_m` (0), `pool_drop_low_m` (0),
`reservoir_control` (from `site.json`; 50/50 if unknown).

Distributions: `fixed`, `uniform`, `normal` (with optional `low`, `high`), `lognormal` (`median`, `gsd`),
`triangular`, `bernoulli`.

## Assumptions to confirm (all are settings, none is tuned)

| Assumption | Where | Ask |
|---|---|---|
| The zone is 10 m across the stream and 20 m along it | `hk/montecarlo.py` `DEFAULT_CONFIG` | SeaPattern |
| Each vertical carries its own Manning flow; no lateral mixing | `hk/section.py` | Block 3 reading (Shiono & Knight) |
| Wetted perimeter equals top width | `hk/section.py` | fine for wide rivers |
| Widths in `reach.csv` were observed at the median pool level | `hk/montecarlo.py` | Block 1 |
| C_T 0.8, C_P 0.35, plant efficiency 0.9 | `DEFAULT_CONFIG` | SeaPattern |
| Net energy: 1D momentum balance | `criteria.net_energy`, flagged `hypothesis` | SeaPattern, Tseng & Musa |
| Which inputs each measurement resolves | `measurement_catalogue.json` | SeaPattern |
| A measurement pins its inputs exactly, so gains are upper bounds | `hk/nextmeas.py` | state it on the slide |

## When a measurement arrives

```bash
node ledger/ledger.mjs observe --site <id> --measurement echo_sounder \
     --set d_mean_m=6.4:0.2 --set shape_r=0.45:0.05 --source "survey 2026-12-05, file X"
node ledger/ledger.mjs run --site <id>
```

`observe` appends the measurement to the evidence log and nothing else; `priors.json` stays as Blocks 1 and 2 wrote
it. Every model result becomes stale until `run` recomputes it. Block 3 applies the measurement as a Bayesian
update: it reweights the draws it already has (about a second), or, if fewer than 5,000 effective draws remain,
draws the measured inputs from their posterior and reruns the twin (about 20 s). Each value needs a standard
deviation. Use `--kind assumption` for anything that is not a real measurement.

Two cases the update handles explicitly (both were silent before 2026-12-05, found in the code review):
a measurement of an input whose prior is a single value (`fixed`, `point`) replaces that value, and `result.json`
lists the input under `update.fixed_priors_replaced`; a measurement of `q95_ratio` at a site whose priors give
`Q95_m3s` resamples the pair (Q50, Q95) jointly.

## When Blocks 1 and 2 deliver or change a site's files

`ledger.mjs run` first calls `11_ingest_site.py`, which checks `site.json`, `reach.csv` and `priors.json` and logs one
evidence entry per input with the kind its own sources state (`measured` counts as observation, `derived` as model).
Priors with `"dist": "point"` are read as fixed values. A `reach.csv` template with empty widths is refused with a
message that says which station is empty.

## Where to go next, across sites

```bash
python3 16_campaign_plan.py --budget 10          # writes sites/campaign.json
```

Takes every site with a current result and picks measurements by information per unit cost, one per site per
round, within the budget. Cost units (low 1, medium 3, high 10) are an assumption in `measurement_catalogue.json`.

## Agents: setting them up for the full demo

Today an agent is an entry in `ledger/agents.json`: a list of Needs it can satisfy and, for deterministic agents, the
command to run. The ledger picks the open Need with the highest priority whose dependencies are met and offers it to
an agent that can take it. An agent's claim counts for nothing; only an evidence entry closes a Need.

Upgrades, in the order that pays off:

1. **Register the Block 1 and 2 fetchers** as deterministic agents: a command that writes its contract file and
   appends evidence. Until then the input Needs are closed by hand.
2. **Add the explainer.** A language model receives only `ledger.mjs brief --site <id>` and writes the site text.
   Its output goes on a slide only if `ledger.mjs explain-check` passes: every number must be in the brief and it
   may not state a class the result does not give.
3. **Expose `status`, `next`, `run`, `observe` and `brief` as MCP tools**, so the same agent session that drives
   slAIdes can drive the ledger. Not built yet; each is a thin wrapper around an exported function.
4. **Deck agent.** Brief plus EasyPlotter figures into `create_draft_deck` over the slAIdes MCP. Test sign-in first.

Tests before anything is shown:

| Test | Command | Pass means |
|---|---|---|
| Physics | `python3 verify_block3.py` | 26 checks pass |
| Information | `python3 verify_block4.py` | 14 checks pass |
| Ledger | `node --test ledger/test_ledger.mjs` | 10 tests pass |
| External references | `python3 verify_external.py` | 13 checks pass (needs pyswmm) |
| Viewer solver | `python3 viewer/verify_viewer.py` | PASS |
| Each real site | `node ledger/ledger.mjs check --site <id>` | invariants hold; no stale warning |
| Seed stability | rerun Block 3 with `--seed 1` and `--seed 2` | class does not change |
| Explainer | run it 10 times per site through `explain-check` | 10 of 10 pass; otherwise tighten the prompt |
| Fault drills | delete `reach.csv`; edit an old evidence line; register an agent that writes nothing | the run stops with a reason; `check` reports the chain; the Need stays open |
| Rehearsal | full run for all sites, timed | fits the slot with margin |

Do not claim that this coordination beats another method: PLH's own `REAL_AGENT_FINDINGS.md` says there is no
comparative evidence yet. What the demo can show honestly is the mechanism: a measurement arrives, Needs reopen, and
the same agents get different work.
