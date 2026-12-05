# Norrsken Fixathon, SeaPattern: hydrokinetic screening below hydropower plants

Classifies existing hydropower sites as **suitable / unsuitable / uncertain** for hydrokinetic turbines, with a
probability, and names the measurement that would settle each uncertain site. Criterion (SeaPattern): within 1 km
downstream of the outlet, a zone of at least 10 m x 20 m with depth >= 5 m at low water and depth-averaged velocity
> 1.3 m/s at least 50 % of the time.

**What the agents added, and how they were checked:** [AGENTS_RESULTS.md](AGENTS_RESULTS.md).

## Run it, step by step

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-blocks-3-5.txt
```

| Step | Script | What it does | Writes |
|---|---|---|---|
| **Blocks 1-2: data (Filip)** | | | |
| 06 | `06_stage_a_candidates.py --countries SE` | snap every JRC plant to HydroRIVERS, keep the top 40 per country | `auto/candidates.csv` |
| B | `stage_b/b_flow_glofas.py --all`, `b_control.py --all`, `b_widths.py --all`, `b_dem.py --all` | daily flow, downstream control, widths, DEM head and slope for the candidates | `auto/stage_b/<id>/` |
| 07-09 | `07_stage_c_rank.py`, `08_run_batch.py`, `09_europe_report.py` | reserved for Block 1 (not written yet) | |
| **Blocks 3-5: twin, next measurement, evidence** | | | |
| 10 | `10_bridge_stage_b.py --all` | assembles `sites/<id>/reach.csv` and `priors.json` from stage B (until step 07 exists) | `sites/<id>/` |
| 11 | `11_ingest_site.py --site <id>` | logs the inputs and their sources as evidence | `sites/<id>/evidence.jsonl` |
| 12 | `12_hydraulic_twin.py --site <id>` | Monte Carlo hydraulic twin: P(suitable), class, per-criterion p | `sites/<id>/result.json` |
| 13 | `13_next_measurement.py --site <id>` | which measurement settles the class (information gain, SURD) | `result.json` |
| 14 | `14_run_sites.py --all --jobs 2` | steps 11-13 plus the ledger check for every ready site | `sites/summary.csv` |
| 15 | `15_scenarios.py --site <id>` | open conditions: pool control, free outfall, zone position, ... | `sites/<id>/scenarios.json` |
| 16 | `16_campaign_plan.py --budget 10` | which measurements to buy first, across sites | `sites/campaign.json` |
| 17 | `17_low_water_sensitivity.py` | how much each class depends on the low-water assumption | `sites/low_water_sensitivity.csv` |
| 18 | `18_agent_findings.py --contest <dir> --site <id>` | verified findings of research agents into the evidence log; downstream control and the reservoir's legal range become a measurement the twin applies | `sites/<id>/evidence.jsonl` |
| 19 | `19_turbine_envelope.py` | exploration: which turbine requirement (depth, velocity) each site could meet; does not change the class | `sites/turbine_envelope.csv` |
| 20 | `20_scan_sweden.py` | screening of every large-river kilometre in Sweden (SWORD + HydroRIVERS, cached): below existing plants and new locations | `sites/scan_SE.csv`, `sites/scan_SE.geojson` |
| 21 | `21_screen_all_plants.py` | screening of every plant in stage A (all countries run in step 06), no stage B needed; a ranking aid, misses sites (see its docstring) | `sites/screen_all_plants.csv` |

For the usual case (stage B already in `auto/`) three commands are enough:

```bash
python 10_bridge_stage_b.py --all
python 14_run_sites.py --all --jobs 2
python 17_low_water_sensitivity.py
```

Evidence ledger and agents (Node 18+): `node ledger/ledger.mjs status --site H202`, `... next`, `... run`,
`... check`, `... observe --site <id> --measurement echo_sounder --set d_mean_m=6.4:0.2 --source "..."`.

## Checks

```bash
python verify_block3.py       # hydraulics and Monte Carlo (30 checks)
python verify_block4.py       # information measures (14)
python verify_external.py     # against EPA SWMM and published results (13; needs pyswmm)
node ledger/test_ledger.mjs   # ledger (10)
```

## Other files

- `hk/`: the model (section geometry, backwater solver, Monte Carlo, information measures, contract).
- `ledger/`: evidence ledger and agent definitions. `viewer/`: interactive twin explorer.
- `tools/`: `status.py`, `push_data.py` (Block 1), `provisional_site.py` (a site with no stage B data),
  `make_synthetic_site.py` (test sites).
- `01_sites.py` to `05_agent_enrich.py`: Block 1's first, Sweden-only scripts.
- Details: `BLOCKS_3_5.md` (model, limitations, agents), `HANDOVER.md` (Block 1 status), `HANDOFF.md` (file formats).

## Current result (Sweden, 30 of 40 candidates)

8 uncertain, 22 unsuitable, none suitable (`sites/summary.csv`). Olidan moved from unsuitable (0.08) to uncertain (0.37)
after a research agent found the regulated water levels below it: see **[AGENTS_RESULTS.md](AGENTS_RESULTS.md)**. All provisional: depth is an assumed prior
(median 5 m, factor 2) and outlets are plant points, not verified tailrace outlets.
