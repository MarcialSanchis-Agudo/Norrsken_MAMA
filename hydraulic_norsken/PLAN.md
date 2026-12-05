# Fixathon Track 1 (SeaPattern): work plan

Written 2026-12-04, 19:00. Companion files: `verify_hydrokinetic_screening.py`, `VERIFICATION.md`.

Goal: for 4 to 6 Swedish hydropower sites, classify each as suitable, unsuitable or uncertain for hydrokinetic
turbines in the first 1 km below the outlet, with a confidence and the next measurement worth making.

Rule for everyone: every number carries a `kind` (observation, model or assumption) and a source. No block reports a
result its own check has not passed.

## 0. Contract (everyone, first 30 minutes)

Blocks only talk through files in `sites/<site_id>/`. Agree on this before anyone writes code.

| File | Written by | Content |
|---|---|---|
| `site.json` | Block 1 | id, name, river, JRC id, plant (P_MW, head_m, turbine type), outlet (lat, lon, source, verified), downstream control (reservoir, free or unknown; level_m; source) |
| `reach.csv` | Block 1 | s_m from 0 to 1000 along the centreline, width_m, width_sd_m, source |
| `discharge.csv` | Block 1 then 2 | time, Q_m3s, kind, source. Daily from Block 1, hourly from Block 2 |
| `priors.json` | Blocks 1, 2, 3 | one entry per uncertain input: distribution, parameters, source |
| `samples.parquet` | Block 3 | one row per Monte Carlo draw: sampled inputs, depth_ok, velocity_ok, zone_ok, suitable, net_energy_ratio |
| `result.json` | Blocks 3, 4 | p_suitable, class, per-criterion probability and status, ranked next measurements |
| `evidence.jsonl` | all, via Block 5 | append-only: need, value, kind, source, retrieved_at, by |

Class rule, fixed now and not tuned later: suitable if p >= 0.8, unsuitable if p <= 0.2, otherwise uncertain.

Block 3 starts on a synthetic site (rectangular channel, known answer) so it does not wait for Block 1.

## 1. Sites and geometry (GIS and data person)

- Pick 4 to 6 sites. The starter demo uses four on Ångermanälven; start there.
- Find the real outlet. JRC points mark the plant, and Swedish underground plants can discharge through a tailrace
  tunnel far from the powerhouse. Check each against a map.
- Width along the first 1 km, from a water mask or mapped water polygons.
- The downstream control: is the reach the head of the next reservoir, and at what level.
- Daily discharge from SMHI S-HYPE for the subcatchment.
- Stage 0 funnel for the map: for all Swedish JRC plants, median discharge divided by width, compared with 6.5 m2/s.

Check: outlet lies on water; flow direction confirmed; S-HYPE subcatchment matches the plant.

## 2. Flow regime and operation (time-series person)

- Design discharge from plant data: Q = P / (rho g H eta).
- Hourly flow from generation, because daily discharge hides hydropeaking and the velocity criterion is a fraction
  of time. Source to confirm: Rebase Grid API generation by type, or ENTSO-E.
- Flow duration curve at hourly resolution, with an uncertainty band; the low-water flow for the depth criterion.

Check: hourly flow averages back to the daily series; implied annual energy matches reported generation.

## 3. Hydraulic twin (fluid mechanics person)

- Steady gradually varied flow along the 1 km reach, downstream boundary set by the pool level.
- Lateral velocity distribution over a parametrised cross-section, so the 10 m by 20 m zone can be tested.
- Priors on what nobody knows: bed level, section shape, roughness, pool level.
- Monte Carlo over priors and the flow duration curve; evaluate the criteria per draw.
- Fourth criterion: net energy, i.e. turbine gain against plant head loss from the stage rise.

Seed: `verify_hydrokinetic_screening.py` already has the flow-profile right-hand side and the loss/gain ratio.

Check: uniform channel returns normal depth; stage-rise decay matches the verified 0.885 at 1 km; lateral profile
integrates back to Q.

## 4. Uncertainty to next measurement (information person)

- From `samples.parquet`, compute how much each unknown tells you about the class label.
- Decompose into unique, redundant and synergistic parts, so the recommendation can be a pair of measurements.
- Measurement catalogue with a cost class: echo-sounder transect, ADCP transect, pressure logger, owner's operating
  log, satellite pass.
- Baseline to compare against: plain variance-based sensitivity. State what the decomposition adds.

Check: reproduce a known toy case (SURD example E01); information gains do not exceed the entropy of the label.

## 5. Evidence ledger and agents (PLH person)

- Each unassessed item per site is a Need. A Need is satisfied only by an `evidence.jsonl` entry.
- Priority of a Need is the information gain from Block 4.
- Agents are the fetchers and solvers from Blocks 1 to 3, called deterministically. An LLM only explains results.

Check: a criterion cannot change status without an evidence entry.

## 6. Demo and submission (whoever finishes first; start by hour 6)

- Map with the funnel; one page per site with class, confidence and next measurement.
- Three or four key figures as EasyPlotter recipes, pasted into slAIdes as native charts.
- One site dossier deck built through the slAIdes MCP; short video.

## Team split

| People | Split |
|---|---|
| 4 | A: Blocks 1 and 6. B: Block 2, then helps 6. C: Block 3. D: Blocks 4 and 5 |
| 3 | A: Blocks 1 and 2. B: Block 3. C: Blocks 4 and 5. Block 6 shared from hour 6 |

## Milestones (hours from 19:00; confirm the real deadline)

| Hour | State |
|---|---|
| 1 | Contract agreed; synthetic site passes through Blocks 3 and 4 |
| 4 | One real site end to end, however rough |
| 8 | All sites; next-measurement ranking; ledger |
| 11 | Code freeze; deck and video |

## Reuse

| Asset | Verdict | Notes |
|---|---|---|
| `verify_hydrokinetic_screening.py` | Reuse | Seed of Block 3 |
| SURD `it_tools.py`, `surd.py` (Desktop/SURD/SURD/utils) | Reuse, core of Block 4 | Takes a joint histogram with the target on the first axis. Needs `pymp`. Keep to 4 or 5 inputs and at least 1e5 draws. Used here without time lags |
| PLH `need.mjs`, `responsibility.mjs`, `allocator.mjs` | Reuse narrowly | Ledger and priority only. Skip TaskPacks, the experiment matrix and the Claude Code adapter. `REAL_AGENT_FINDINGS.md` says there is no comparative evidence yet, so do not claim PLH outperforms anything |
| slAIdes MCP | Reuse | `create_draft_deck`, `create_chart`, `create_equation`, `create_table`, live-data bindings. Test sign-in from an agent in the first hour |
| EasyPlotter | Reuse for key figures only | No headless route found in the pinned checkout; it is GUI then "Copy slAIdes chart". Native charts are line, area, scatter, bar, up to 2,000 points |
| MamasBrain1 coupling | Use as pinned | Do not develop it tonight |
| SHAP results, VAE and POD code | Do not reuse | Specific to turbulence data. The 1D twin is already fast enough that no surrogate is needed |
| AgentPortfolio | Not inspected | Skip unless its prototype server saves time on the demo page |

## Reading, in priority order

| Who | Source | Question it answers |
|---|---|---|
| Block 3 | Tseng & Musa, Renewable Energy 238 (2025) 121916 | Is our loss/gain estimate right; what siting distance gives net gain |
| Block 3 | Garrett & Cummins, J. Fluid Mech. 588 (2007) 243 | How much of the power removed from the flow is usable |
| Block 3 | Houlsby, Draper & Oldfield (2008), open-channel actuator disc | Free-surface drop across a turbine row |
| Block 3 | Shiono & Knight, J. Fluid Mech. 222 (1991) | Lateral velocity distribution in a compound section |
| Blocks 1, 3 | Leopold & Maddock (1953); Andreadis et al. (2013) | Prior on depth from discharge and width |
| Block 2 | Rebase Grid API docs; ENTSO-E generation per unit | Is hourly hydro generation available for SE1 to SE4 |
| Block 1 | SMHI S-HYPE documentation; SMHI dam register | How regulation is modelled; pool levels |
| Block 4 | Martínez-Sánchez, Arranz & Lozano-Durán (2024), SURD; Saltelli on Sobol indices | What the decomposition adds over standard sensitivity analysis |
| Block 6 | IEC TS 62600-301:2019 | What a formal river resource assessment requires, to frame the next measurement |

Entries without a check this session (cited from memory): Houlsby et al., Shiono & Knight, Leopold & Maddock,
Andreadis et al., Saltelli, and the SURD paper details.

## Open questions

| Question | Who asks whom |
|---|---|
| Does a stage rise from the turbines reach the plant at SeaPattern's sites; have they measured it | Block 3 asks SeaPattern |
| Where does bed level come from in Sweden without a survey | Block 1 asks SeaPattern and the data mentor |
| Is hourly discharge or generation per plant obtainable | Block 2 asks Rebase |
| Do turbine dimensions fix the 10 m by 20 m by 5 m zone | Block 3 asks SeaPattern |
| Submission format and deadline | Block 6 asks organisers |
