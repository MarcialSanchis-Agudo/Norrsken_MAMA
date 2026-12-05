# Verification log: Fixathon Track 1 (SeaPattern) screening physics

Script: `verify_hydrokinetic_screening.py` (numpy, sympy, scipy). Run 2026-12-04.

| Claim | Type | Check | Result |
|---|---|---|---|
| Thresholds (h >= 5 m, U > 1.3 m/s) imply unit discharge q >= 6.5 m2/s, Fr = 0.19, 65 m3/s through a 10 m wide zone | kinematic | direct arithmetic | pass |
| Kinetic flux 1.1 kW/m2 at 1.3 m/s, 4.0 kW/m2 at 2.0 m/s; 1-3 GWh/yr = 114-342 kW mean | arithmetic | direct | pass |
| Friction slope at threshold (Manning, wide channel, n = 0.025-0.035) = 1.2e-4 to 2.4e-4 | formula | direct | pass |
| Linearised backwater decay length L = 3 h (1 - Fr^2) / (10 S0) | dynamical (steady GVF) | sympy derivative of the GVF right-hand side; full nonlinear GVF integration 1 km upstream | 0.8849 (ODE) vs 0.8844 (linear) of a 1 cm rise remains |
| L = 6-12 km at threshold conditions, so 85-92 % of a stage rise 1 km downstream reaches the outlet | dynamical | same script, n sweep | pass |
| Hydropower loss / hydrokinetic gain = eta C_T / (C_P (1 - Fr^2)) when the full stage rise reaches the plant | dynamical, 1D momentum balance | sympy | 1.4 (Betz) to 2.1 (C_T 0.8, C_P 0.35), eta = 0.9 |
| Parabolic section, u ~ h^(2/3): thalweg velocity = 1.17 x section mean | model assumption | numerical quadrature | pass |

Not verified: the loss/gain result is a 1D uniform-channel estimate with no site data. It has not been checked
against Tseng & Musa (Renewable Energy 238, 2025, 121916), whose full text was not read, nor against any SeaPattern
measurement. Treat it as a hypothesis to test with SeaPattern, not as a finding.

## Data layer (2026-12-04, 19:15)

Script: `01_sites.py --selftest`.

| Claim | Check | Result |
|---|---|---|
| lat/lon to SWEREF 99 TM matches SMHI's own map projection | pyproj EPSG:3006 against the value the SMHI page computed for Kilforsen | residual 7e-10 m |
| JRC database has 4,264 plants, 147 in Sweden, 79 of them >= 50 MW | pandas count on the downloaded CSV | pass |
| SMHI point lookup, subcatchment chain and Excel endpoints exist and answer | called from a browser for all 147 Swedish plants; 146 resolved, 1 outside the model | pass |
| 48 of 146 plant points fall in a subcatchment draining less than half of one within 3 steps downstream | computed in the browser from the SMHI answers | flag for a map check, not proof of a wrong join |
| Excel file has a daily sheet named `Dygnsvärden` | sheet names read from one file (subid 15074) | pass |

Not verified: `fetch_discharge()` has never run against a real file. Column names inside `Dygnsvärden` were not read.
The Python calls to SMHI were not run from Python (no network in the sandbox); only the same URLs from a browser.

## Blocks 3 to 5 (2026-12-04, 19:30)

Scripts: `verify_block3.py`, `verify_block4.py`, `ledger/test_ledger.mjs`.

### Block 3: hydraulic twin (`verify_block3.py`, 21 of 21 pass)

| Claim | Type | Check | Result |
|---|---|---|---|
| Power-law section: A = T h / (1 + r) | kinematic | quadrature of local depth, 25 random sections | 1e-11 relative |
| Lateral velocity u(y) = Q h(y)^(2/3) / (T h^(5/3) I(r)) integrates back to Q | kinematic | quadrature | 8e-12 relative |
| I(r) = Gamma(1+r) Gamma(8/3) / Gamma(8/3+r) | kinematic | quadrature | 1e-11 relative |
| Momentum function: dM/dh = A (1 - Fr^2) for this section, so thrust = rho g A (1 - Fr^2) dh | kinematic | finite difference of M | 8e-8 relative |
| Parabola: thalweg velocity = 1.1725 x section mean | model | closed form vs earlier 1.17 | consistent |
| Critical depth and normal depth closed forms | kinematic | Fr^2 = 1 and Sf = S0, 2000 random cases | 3e-15 |
| dE/dh = 1 - Fr^2; dSf/dh = -2 (5/3 + r) Sf / h | kinematic | finite differences | 2e-7; 3e-10 |
| Uniform rectangular channel returns normal depth (free outfall, and pool at normal depth) | dynamical | standard step, 200 cases x 51 stations | 2e-11 m |
| 1 cm stage rise 1 km downstream: 0.8849 reaches the outlet | dynamical | standard step vs ODE; vs earlier log | 6e-8; 2e-5 |
| Tangent-linear transmission d h_0 / d h_j | dynamical | finite difference on non-prismatic reaches | 7e-6 |
| Standard step on a non-prismatic reach | dynamical | independent ODE with the dA/ds term, 6 random reaches | 3e-6 m |
| Thalweg velocity does not fall when Q rises, so "exceeded 50 % of the time" is the value at Q50 | dynamical, model | 400 draws x 51 stations, both boundary types | no decrease found |
| Monte Carlo on the synthetic rectangular site equals the closed form, draw by draw | statistical | 20,000 draws | 0 mismatches |
| Net-energy ratio = eta C_T / (C_P (1 - Fr^2)) x transmitted fraction (rectangular) | dynamical | Monte Carlo vs formula | 9e-16 |
| Known-answer sites (suitable, too shallow, too slow) | model | deterministic priors | classified as designed |
| p_suitable is stable across seeds at 100,000 draws | statistical | seeds 0, 1, 2 | rect 0.4898, 0.4857, 0.4864; pool 0.5685, 0.5669, 0.5696 |

Not verified: the lateral model has no lateral mixing and was not compared with Shiono & Knight or with data. The
net-energy ratio remains a 1D hypothesis, not checked against Tseng & Musa or any measurement. The
velocity-rises-with-Q check is empirical over sampled cases, not a proof. The zone orientation (10 m across, 20 m
along) is an assumption. Both sites are synthetic; no real site has been run.

### Block 4: next measurement (`verify_block4.py`, 13 of 13 pass)

| Claim | Type | Check | Result |
|---|---|---|---|
| SURD reproduces E01: duplicated input 1 bit redundant; single driver 1 bit unique; XOR 1 bit synergistic | kinematic | 1e6 samples | 2e-6 bits |
| The copied `surd()` equals the original in Desktop/SURD/SURD/utils/surd.py | code | 20 random joint distributions | identical |
| `mutual_info_bits` equals SURD's MI for every input subset; SURD terms sum to the joint MI | kinematic | 20 random distributions | 2e-12; 3e-17 |
| Threshold label: Sobol index 1 and P(resolve) 1 for the driver, 0 for the bystander | kinematic | toy case | within 3e-3 |
| XOR label: first-order indices 0, single gains 0, pair gain 1 bit, all synergy | kinematic | toy case | within 1e-4 |
| No gain exceeds the label entropy; shuffled labels carry under 0.01 bits | statistical | both synthetic sites | holds; bias 0.005 bits |

Not verified: SURD is used without time lags; the E01 check uses the notebook's joint distributions without the lag.
Gains assume a measurement pins its inputs exactly, so they are upper bounds. Pair gains are computed at 3 bins per
input and are lower than single gains computed at 8 bins; compare a pair only with the same-binning member gains
stored beside it. Which inputs each measurement resolves (`measurement_catalogue.json`) is an assumption.

### Block 5: ledger (`node --test ledger/test_ledger.mjs`, 9 of 9 pass)

Python and Node agree on the state version and the evidence chain. Model Needs stay open until evidence exists for the
current inputs. A changed criterion or class in `result.json` without evidence is reported. An edited evidence line
breaks the chain. A measurement reopens the model Needs. An agent that writes no evidence leaves its Need open. The
explanation check rejects an invented number and a wrong class.

Run record: all three suites run 2026-12-04 about 19:25 in Claude's Linux sandbox on this computer (Python 3.10.12,
numpy 2.2.6, scipy 1.15.3, Node 22.23). Not run with the Mac's own Python or Node.

## Viewer (2026-12-04, 20:05)

Script: `viewer/verify_viewer.py`. The page `viewer/twin_explorer.html` runs a JavaScript port of the twin
(`viewer/twin_solver.js`).

| Claim | Check | Result |
|---|---|---|
| The JavaScript solver reproduces the Python twin | 600 draws from the two synthetic sites: depth profile, transmission, bands, loss over gain, criteria | max difference 2e-11 m in depth, 3e-13 in transmission, 3e-14 in loss over gain; 0 criteria mismatches |
| The 12 equations on the page are valid TeX | KaTeX 0.16.9 with errors thrown | 0 errors |

Not verified: the equations as rendered in a browser (the sandbox could not load KaTeX from the CDN), and the page's
layout below the first three figures.

## Against external references (2026-12-04, 20:35)

Script: `verify_external.py` (needs `pip install pyswmm`). 13 of 13 pass.

| Part of the twin | Reference | Check | Result |
|---|---|---|---|
| Backwater method | EPA SWMM 5 (pyswmm 2.2.0, swmm-toolkit 0.17.0), dynamic wave run to steady state | A textbook standard step with SWMM's own conveyance against SWMM, rectangular and parabolic channels, pool 1 m above reference | 4e-5 m and 3e-5 m |
| Twin where a pool sets the level | SWMM | Twin depth profile against SWMM, same two channels | within 0.021 m (0.3 %) |
| Twin with a free outfall | SWMM | Mean velocity in uniform flow | twin 4.8 % faster (rectangular 100 m), 8.2 % faster (parabola 160 m): 1.359 against 1.256 m/s |
| Turbine stage rise | Houlsby, Draper & Oldfield (2008) open-channel actuator-disc cubic, as printed in arXiv 2408.16705 eq. 14 | Twin formula C_T B U^2 / (2 g (1 - Fr^2)) against the cubic, 2000 random cases, blockage up to 10 % | within 0.5 % |
| Lateral velocity | Shiono & Knight method with lateral mixing, secondary-flow term set to zero | Fastest point with mixing over without, equal discharge, 160 m parabola | 0.997 at lambda 0.07; 0.989 at 0.24 |
| SKM solver itself | Analytic constant-depth SKM solution | Numerical scheme | 3e-6 m/s |

What this shows. The solver's method is sound: the same equations in SWMM agree to hundredths of a millimetre. The
twin's two simplifications matter little where a pool sets the level, and matter where friction sets it: wetted
perimeter taken as top width (4.8 %), and conveyance summed per vertical where SWMM uses one hydraulic radius for the
whole section (8.2 %). Neither is the truth: the single-radius form is known to under-convey a section of varying
depth and the per-vertical form to over-convey it. The difference straddles the 1.3 m/s threshold, so the conveyance
form should become an uncertain input. Lateral mixing is small for wide sections and grows as the section narrows
(0.973 at 40 m width, lambda 0.07).

Not verified: nothing here is field data. SWMM is a second model, not a measurement. The secondary-flow term of the
Shiono & Knight method was set to zero, and lambda 0.07 is the conventional value, not one fitted to these rivers.
The Houlsby report itself could not be read (the file did not parse); the cubic was taken from a later paper that
reprints it and was re-derived here as a momentum balance (residual 1e-12). The upstream transmission of the stage
rise and the loss-to-gain ratio are still unchecked against Tseng & Musa or measurements.
The statement about which conveyance form over- or under-conveys is the usual textbook view, cited from memory and
not checked in this session.

## Review notes applied (2026-12-04, 20:45)

| Change | Check | Result |
|---|---|---|
| Class rests on the three brief criteria; net energy is a separate flag (`net_energy_flag`, evidence `flag.net_energy`) | `verify_block3.py` check 9: class label unchanged when turbine coefficients are made harsh or mild, 20,000 draws; `ledger.mjs check` requires p_suitable = zone criterion | 0 draws differ; holds on both sites |
| Both synthetic sites rerun after the code change | `ledger.mjs run`, then `check`, for `synthetic_rect` and `synthetic_pool` | invariants hold, no stale warning; p_suitable 0.4898 and 0.5685; flag net_loss on both |
| Results go stale when model code changes | `ledger/test_ledger.mjs` test 10 | pass |
| Suites after the change | `verify_block3.py`, `verify_block4.py`, `verify_external.py`, `viewer/verify_viewer.py`, `ledger/test_ledger.mjs` | 23 of 23, 13 of 13, 13 of 13, PASS, 10 of 10 |

Zone location (Monte Carlo, draws with a zone): pool site, a zone starts within 100 m of the outlet in 97.7 % and
only beyond 500 m in 1.0 %. The rectangular site has uniform flow, so a zone is everywhere or nowhere. The outlet
jet is not modelled; see Limitations in `BLOCKS_3_5.md`.

Earlier entries in this file that call net energy a "criterion" predate this change.

## Net energy against the literature (2026-12-04, 20:35)

Scripts: `docs/net_energy/verify_tseng_musa.py` (14 of 14 pass), `docs/net_energy/verify_net_energy_sensitivity.py`
(2 of 2 pass). Full write-up: `docs/net_energy/NET_ENERGY_CHECK.md`.

| Claim | Check | Result |
|---|---|---|
| Tseng & Musa (2025) eq. 10 is their momentum balance (eq. 4) with the drag of eq. 9 | sympy | exact |
| Eq. 10 reproduces their Table 1 modeled rises | 4 cases | within 0.005 percentage points (table rounding) |
| Eq. 10 and the Houlsby cubic (as reprinted in Hunt et al.) are the same momentum balance | 2000 random states, C_T B = 1.5 c_p ε (1+ε) | 8e-12 relative |
| Linearised, Tseng & Musa's rise and loss/gain are our formulas with C_T / C_P = 1.5 (1 + ε) | sympy | exact |
| Their dam-side ratio: max gain/loss about 0.78 (c_p 0.45, η 0.85), 2/3 at η = 1 | grid over Fr, ε | 0.775; 0.6665 |
| Their 5 % recovery distances (Fig. 7 text: 4800, 2000, 1000 h0) | integration of their eqs. 11, 12 | 4801, 2028, 1058 h0 |
| Their eq. 7 end points match the Garrett & Cummins abstract (useful fraction 2/3 to 1/3) | direct | exact |
| SeaPattern threshold, outlet loss/gain: 1.47 (Tseng & Musa closure) and 2.13 (C_T 0.8, C_P 0.35), η 0.9 | eq. 10 + eq. 15 | as stated |
| Break-even distance in a uniform reach, n 0.025 to 0.035: 2.3 to 5.0 km (their closure), 4.5 to 9.9 km (ours) | nonlinear integration, Manning and Chezy | as stated |
| A pool 0.5 to 4 m above normal depth raises transmission from 1 km to 0.92 to 0.99 and drops U to 1.18 to 0.72 m/s | repository solver `hk/backwater.py` | as stated |
| Largest lever on the ratio is C_T / C_P (only the ratio enters), then transmission, then thalweg placement | one-at-a-time swings | ln-swings 0.54, 0.22, 0.16, 0.11 (η), 0.08 (Fr) |

Correction to the first table: the 1.4 to 2.1 ratio leaves out the factor U/u0 that `hk/montecarlo.py` applies when
the turbine sits at the thalweg (0.853 for a parabola). The 1.4 lower end equals Tseng & Musa's ideal closure, an
ideal rotor at maximum power, not a bound on real hardware. The 0.8849 at 1 km is a finite 1 cm rise; the solver's
tangent-linear transmission matches the linear 0.8844.

Found in the paper: for Wanapum and Priest Rapids, Tseng & Musa's quoted "zero loss" distances (28.74 km, 1.74 km)
are 2.5 and 2.4 times shorter than their own eqs. 11 and 12 give. About 30 % of the rise remains there. Cause not
found.

Not verified: Garrett & Cummins beyond the abstract (paywalled); the Houlsby report itself (did not open); values
read off Tseng & Musa's figures; real-rotor C_T / C_P; which Swedish reaches are pool-controlled or have a control
section; any field measurement. The full text of Tseng & Musa was read on screen from the authors' open EGU26
supplement copy.

## Demo (2026-12-04, about 21:15)

Owned files: `demo/` only. Scripts: `demo/tools/build_figures.py`, `write_site_text.mjs`, `rehearse_scene.sh`,
`build_deck_spec.py`, `check_numbers.py`. Everything is built on the two synthetic sites and labelled "SYNTHETIC TEST
SITE". The one exception is Figure 1, which shows real candidate sites from `screen.csv`, labelled as screening data
that has not been run through the twin.

| Claim | Check | Result |
|---|---|---|
| Every number in the figure CSVs, site texts, deck spec and SCRIPT "Say" column traces to `result.json`, `ledger.json` (the site's own or the rehearsal copies) or `screen.csv`; the fig2 draws trace to `samples.parquet` | `check_numbers.py`, compared at the printed precision, as a value or ×100 | 0 untraced; an injected 7.77 and 42.5 are caught |
| Site texts are written from the brief only and pass the explainer check | `write_site_text.mjs` (refuses a stale brief), then `ledger.mjs explain-check` for both sites | ok, ok |
| Figures stay under 2,000 points | row counts | fig1 15; fig2 1,904 each; fig3 5 each |
| Scene: a measurement arrives, Needs reopen, the class changes | `rehearse_scene.sh` on a copy under `demo/rehearsal/`; echo-sounder values from the BLOCKS_3_5.md example, recorded as `kind: assumption` | baseline recomputed with the current code: uncertain, p 0.5685 (equal to the team's rerun); after `observe`, criteria, flag and class Needs reopen ("evidence is for earlier inputs"); after `run`: suitable, p 0.9292; next measurement moves from echo_sounder to operating_log; `check` holds on the copy |
| Nothing outside `demo/` was written by the demo work | sha256 of every file outside `demo/` before and after | changes outside `demo/` are teammates' edits (code at 20:27, synthetic reruns at 20:28, `docs/net_energy/`, this file). The rehearsal used `--root demo/rehearsal` throughout. Exception: early Python runs rewrote `hk/__pycache__/*.pyc` (bytecode only); later runs set `PYTHONDONTWRITEBYTECODE=1` |

Found along the way: for about an hour, the committed synthetic `result.json` files were out of step with
`hk/montecarlo.py`, which made net energy part of `suitable`. `ledger.mjs check` still passed because the state hash
covered inputs only. The 20:27 change (class on three criteria; state hash covers code) fixed both, and the reruns now
reproduce the earlier p values.

Not verified: the slAIdes deck. The slAIdes MCP was not available in this session, so sign-in failed before any call
and `demo/deck/deck_spec_synthetic_pool.json` was not run. Its argument names are unverified guesses. The EasyPlotter
import format was not checked, and the CSVs are long format with a `series` column. `check_numbers.py` is permissive
for small integers, because ledger line numbers put most of them in the allowed set. The rehearsal measurement is
invented, not a survey.

### Follow-up: reach type and measured rotor ratio (2026-12-04, 20:45)

Script: `docs/net_energy/verify_reach_and_rotor.py` (3 of 3 pass).

| Claim | Source | Result |
|---|---|---|
| Each main-stem plant from Edensforsen to Forsmo discharges into the head of the next reservoir (H757, H533, H361, H385, H326) | Länsstyrelsen Bilaga 1 (2024): DG and head per plant | tailwater within 0.0 to 0.5 m of the next DG; amplitudes 1.0 to 1.6 m |
| A generic tidal rotor at maximum power has C_T / C_P 1.98 to 2.12 | Gaurier et al. (2020) Table 5 | mean 2.03; loss/gain at outlet 1.89 at threshold conditions |

Not verified: the Bilaga 1 values were extracted by a fetch tool, not viewed by eye. The Faxälven and Fjällsjöälven
sites were not checked. The distance from Sollefteå to the sea was not checked. The measured rotor is not
SeaPattern's. Speeds above nominal make the ratio about 2 to 3 % low.

## Reach widths from OpenStreetMap (data chat, 2026-12-04, 20:45)

Script: `reach_from_osm.py --selftest`, plus one end-to-end run with the OSM download replaced by synthetic features.

| Claim | Check | Result |
|---|---|---|
| Perpendicular cut returns the channel width | straight channel 80 m; bend of radius 2 km, 60 m; wedge 60 to 160 m | exact to 1e-6 m; bend error below 0.001 m |
| Path follows connected centreline pieces downstream, and `--reverse` flips it | two-piece line, both drawing directions | pass |
| An island splits the cut and only the branch holding the centreline counts | channel 80 m with an island | 50 m as constructed |
| `main()` writes `reach.csv`, `reach_meta.json`, `reach_check.png` in the contract format | mocked OSM features near Forsmo's coordinates | 6 stations, 90 m, bridge and weir found at 300 m and 700 m |

Not verified: no real OpenStreetMap download has been run (the sandbox has no access to Overpass). Whether Swedish
river polygons and centrelines are mapped well enough, and whether lines are drawn in flow direction at each site, is
unknown until `reach_check.png` is inspected per site. The 5 m mapping floor in `width_sd_m` is an assumption.

### Follow-up 2: reach type for all screened sites (2026-12-04, 20:57)

`docs/net_energy/verify_reach_and_rotor.py`, 4 of 4 pass. The tailwater of each plant (DG minus head) lies within
0.5 m of the next reservoir's DG for H766, H617, H697 (taken as Gulsele), H757, H533, H361, H385, H326, and of Lake
Malgomaj for H402. Sollefteå (H716) is the last plant. Break-even there is 2.6 to 46 km for a fall of 1.05 m, and
1.04 km in the steepest case tried (2 m in 3 km, thalweg factor).

Not verified: the levels for H3287 (probably Hjälta), H162 Kilforsen, H336 Ramsele, H737 Edsele, H676 Storfinfors
and H395 Korsselbränna; present sea level against RH00; the river length below Sollefteå; the mapping of H697 to
Gulsele.

## First real site through the pipeline, and scenarios (2026-12-04, 21:25)

| Item | Check | Result |
|---|---|---|
| H716 Sollefteå end to end, provisional inputs | `provisional_site.py`, `ledger.mjs run`, `ledger.mjs check` | invariants hold; p_suitable 0.1054, class unsuitable, marked PROVISIONAL |
| Scenario options | `verify_block3.py` check 10: `n_factor` equals scaling n, `exclude_first_m` 0 changes nothing, 2 km leaves no zone | 0 draws differ |
| Suites | `verify_block3.py`, `ledger/test_ledger.mjs` | 24 of 24, 10 of 10 |

What is real in H716: the flow (S-HYPE daily model, 2010 to 2024: Q50 527, Q95 194 m3/s). What is assumed: width
(constant 110 m from a regime-width rule quoted from memory, sd 35 %), mean depth (median 6 m, factor 1.5), bed slope
(median 2e-4, factor 2), pool drop, and the downstream control (unknown, taken as 50/50). The outlet is the plant
point, not a located tailrace. The class is therefore a property of these priors, not a finding about Sollefteå.
Across seven sets of conditions p ranges from 0.03 to 0.18 and the class stays unsuitable.

### SeaPattern answer and detectability (2026-12-04, 21:15)

SeaPattern (verbal, via the team): staircase plants are common at their sites; they do not know the effect size.
`docs/net_energy/verify_detectability.py`: at Q 330 m³/s and 1.3 m/s, the rise at the plant outlet is 1.5 to 16 mm
for blockage 2 to 20 %, and the plant loss is 4 to 46 kW. That is visible on a tailwater gauge with a few on/off
pairs if the gauge's window noise is about 3 mm (assumed, not measured), and invisible in plant output.

### EasyPlotter block for the net-energy figures (2026-12-04, 21:45)

`docs/net_energy/easyplotter/build_block.mjs`, 4 of 4 pass. For each of 4 figures:
- the EasyPlotter recipe is valid (`validateEasyPlotterRecipe`);
- every command matches its schema in EasyPlotter's `application-commands.json`;
- EasyPlotter's own exporter makes a native slAIdes chart (3 line, 1 bar);
- slAIdes' `importEasyplotterChart` accepts it, with the content hash and recipe tag intact.

Not verified: the recipes were not replayed in the EasyPlotter app; slAIdes' `buildElement` was stubbed; nothing was
pasted into a real deck. See `docs/net_energy/easyplotter/README.md`.

## H716 with mapped widths (2026-12-04, 22:45)

`reach_from_osm.py --site H716` was run on the Mac (OpenStreetMap water polygons). Widths at 0 to 1000 m: 196, 260,
90, 100, 174, 128 m. `reach_check.png` inspected: the path runs east, downstream. Evidence for `input.reach` is now
kind model. Rerun through the ledger: p_suitable 0.1462, class unsuitable, still PROVISIONAL (depth, bed slope, pool
level and downstream control assumed). `ledger.mjs check`: invariants hold.

Not verified, and it matters here: (1) an island splits the river from about 300 to 900 m and the widths at 400 and
600 m are the southern branch only, while the twin sends the whole discharge through that branch, so velocity
there is overstated; every qualifying zone lies beyond 300 m, in that stretch. (2) The outlet is the JRC plant point,
154 m from the mapped river line; the dam appears to lie a few hundred metres upstream of the path start. (3) With a
pool setting the downstream level the scenario gives p 0.27, class uncertain, so the class is not robust to the
unknown control.

## Feedback loop with competing agents (2026-12-04, 22:55)

`ledger/test_feedback.mjs` 8 of 8 pass, and `ledger/test_ledger.mjs` still 10 of 10. The tests cover:
- the judge rules (agreed, single source, contested, unresolved, abstentions);
- the real agents on H716 and H385, read only;
- refine needs: only assumed inputs, ranked by information;
- write-back in a temporary copy: priors updated, evidence chain intact, model needs follow the inputs, the site
  stays provisional, repeating a decision is idempotent.

First real run, H716: two independent agents agreed that the reach below Sollefteå is free. The ledger reran;
p_suitable went from 0.1462 to 0.0172, still unsuitable, and the remaining work is all field data, echo sounder
first. See `ledger/FEEDBACK.md`.

Not verified:
- The Länsstyrelsen values in `nap_levels` were extracted by a fetch tool.
- `shype_topology` is a proxy, and on four main-stem sites it disagrees with the levels.
- `contested_weight` 0.9 is a setting, not a calibrated probability.
- `reach_from_osm` was not run as an agent here.

## Review round (2026-12-05, 08:50)

Run on the Mac's Linux shell:
- `verify_block3.py`: 26 of 26.
- `verify_block4.py`: 13 of 13. The blocks 3–5 handover says 14 of 14; the script on disk has 13 checks.
- `ledger/test_ledger.mjs`: 10 of 10.
- `ledger/test_feedback.mjs`: 9 of 9.
- `verify_external.py`: not run here (pyswmm not installed).

| Finding | Where | Status |
|---|---|---|
| A measurement that contradicts a `fixed` or `point` prior is ignored silently. Example: depth 9.0 ± 0.2 m against a fixed 6.0 m leaves weights all 1 and the posterior at 6.0 | `hk/montecarlo.py` `likelihood_weights` / `draw_inputs` | open; matters once Filip's `point` values arrive |
| The feedback loop wrote `priors.json`, against the new rule | `ledger/feedback.mjs` | fixed: decisions are now observations in the evidence log; H716 migrated, p 0.0168 (0.0172 before, within noise) |
| The campaign plan spends on a site whose class is already settled (H716 unsuitable; echo sounder P(settles) 0.97) | `hk/campaign.py` | design note |
| `measure.agents.*` needs show `<field_team>` as their agent (agents.json pattern `measure.*`) | `ledger/agents.json` | cosmetic |

## Code certification (2026-12-05, 09:11)

See `docs/certification/CERTIFICATION.md`. It covers 28 files fingerprinted in `docs/certification/fingerprint.txt`;
the code was unchanged during the runs.

Independent checks: `certify_physics.py` 15 of 15, `certify_information.py` 15 of 15, `certify_ledger.mjs` 7 of 7.
Existing suites on the same bytes: `verify_block3.py` 27 of 27, `verify_block4.py` 13 of 13, `verify_external.py`
13 of 13, `test_ledger.mjs` 10 of 10, `test_feedback.mjs` 9 of 9.

Defects:
- **D1:** a measurement against a fixed or point prior is ignored without warning.
- **D2:** `q95_ratio` observations are ignored by posterior sampling when the prior gives `Q95_m3s`.

Limitation: an edit to the newest evidence line goes undetected until the next append.

Not certified:
- site results (all stale since the 08:52 code change);
- near-critical draws;
- the EasyPlotter block (MamasBrain1 is missing locally);
- the physical validity of the model.

## Blocks 3 to 5 on Block 1's real data (2026-12-05, 09:45; blocks 3–5 chat)

Code changed after the 09:11 certification: `hk/montecarlo.py`, `run_block3.py`, `verify_block3.py`,
`bridge_stage_b.py`, `BLOCKS_3_5.md`; new `low_water_sensitivity.py`. `docs/certification/fingerprint.txt` no longer
matches these files.

- **D1 and D2 fixed.** A measurement of an input whose prior is a single value now replaces it
  (`update.fixed_priors_replaced` in `result.json`). A `q95_ratio` measurement at a site whose priors give `Q95_m3s`
  now resamples (Q50, Q95) jointly. `verify_block3.py` check 13: posterior mean and sd against the measurement,
  residual 6e-5; joint sampling against importance weighting, residual 3e-4; draws without measurements identical.
  End to end on a copy of H202: `observe q95_ratio=0.9:0.01`, posterior 0.8998 ± 0.010, ledger invariants hold.
- **Rerun on the Mac after the change:** `verify_block3.py` 30 of 30, `verify_block4.py` 14 of 14,
  `certify_physics.py` 15 pass, `certify_information.py` 15 pass, `certify_ledger.mjs` 7 pass,
  `test_feedback.mjs` 9 of 9. Cloud: `test_ledger.mjs` 10 of 10, `verify_external.py` 13 of 13 (before the D1/D2
  change; it does not use the update code), viewer solver PASS.
- **30 Swedish sites** (Filip's `auto/stage_b`, through `bridge_stage_b.py` and `run_all.py`, 100,000 draws, run in
  the cloud clone; table in `results_SE/summary.csv`): 7 uncertain, 23 unsuitable, none suitable; every ledger check
  ok. Rerun after the D1/D2 change: `summary.csv` byte-identical.
- **Low-water sensitivity** (`results_SE/low_water_sensitivity.csv`, 20,000 draws): with low-water flow = median
  flow and no pool drawdown, 20 sites stay unsuitable, 5 change class (H202 0.61 → 0.83 and H305 0.29 → 0.82 to
  suitable; H1526, H716, H517 to uncertain).

Not verified:
- No real site has a measured depth; the depth prior (median 5 m, factor 2) is an assumption, so every class is
  provisional. Outlets are JRC plant points, not verified tailrace outlets.
- 26 of the 30 sites carry Block 1's `regulated_low_flow` flag; Block 3 still uses Q95 for the depth test.
- H1669 Sils and H805 Kattstrupeforsen share one reach (JRC points 65 m apart): one site counted twice.
- 10 Swedish candidates have incomplete widths and were not run. `test_ledger.mjs` was not rerun on the Mac.
- H716 and the synthetic sites in this folder are stale against the new code (`node ledger/ledger.mjs run`).
