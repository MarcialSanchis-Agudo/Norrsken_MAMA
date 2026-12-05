# What the agents added: results so far (5 Dec 2026)

The twin can only say "uncertain" for most sites because depth and the water level below the plant are not in any
open dataset. Research agents look for that information in public documents (permits, court rulings, SMHI,
VISS, Trafikverket). Their claims are checked by a separate verifier before anything reaches the model:
a claim counts only if the verifier opened the page and saw the number (`18_agent_findings.py`).

## 1. One finding changed a result: Olidan (H517)

| Step | Evidence | P(qualifying zone) | Class | Next measurement |
|---|---|---|---|---|
| Open data only | river below the plant assumed free-flowing | 0.08 | unsuitable | operating log |
| + agent finding | regulated water levels below the locks: Trafikverket, *Slussar i Trollhätte kanal*, permit annex B (2025), Table 3 | **0.37** | **uncertain** | echo sounding (resolves 61 % of what remains) |
| Scenario only, not counted | + the planned 6.3 m fairway from the same document | 0.97 | (suitable) | |

The finding is logged in `sites/H517/evidence.jsonl` with its source and page; `sites/H517/result.json` and
`sites/summary.csv` carry the updated result. The fairway case is not counted: the channel is not built and a turbine
cannot sit in a fairway. Files: `hydraulic_norsken/depth_agent_demo/` (caseL = levels, caseLD = levels + planned depth).
This step was run by hand today; running it automatically for every uncertain site is the next build.

Without the agent, Olidan would have been dropped. With it, it is one of the 8 sites worth a field day.

## 2. How reliable are the agents? Six blind contests

Two agents got the same frozen task per site; the benchmark facts were written down and hashed before they started;
an independent verifier opened every cited source. Scores: share of claims the verifier confirmed, and the registered
composite (claim support 45 %, topic coverage 15 %, unknown handling 15 %, benchmark recall 25 %, calibration 10 %).

| Round | Site | Claims confirmed, agent A / B | Benchmarks found, A / B | Composite, A / B |
|---|---|---|---|---|
| 1 | H737 Edsele | 92 % / 92 % | 1 / 2 of 4 | 0.78 / 0.83 |
| 2 | H737 Edsele | 93 % / 81 % | 2 / 3 of 4 | 0.82 / 0.83 |
| 3 | H336 Ramsele | 85 % / 94 % | 2 / 2 of 2 | 0.93 / 0.93 |
| 3 | H716 Sollefteå | 79 % / 83 % | 1 / 0 of 3 | 0.78 / 0.69 |
| 4 | H757 Edensforsen | 100 % / 95 % | 1 / 2 of 3 | 0.91 / 0.91 |
| 5 | H326 Forsmo | 89 % / 100 % | no benchmarks set | 0.69 / 0.70 |
| 6 | H326 Forsmo | 75 % / 69 % | no benchmarks set | 0.63 / 0.58 |

Across all rounds, 69 to 100 % of agent claims were confirmed in the cited source. Unconfirmed claims never reach the
twin. These are pilot comparisons on single sites: they show the checking works, not that one agent is generally better,
and they do not validate the hydraulic model. Details, raw reports and verifier notes: `hydraulic_norsken/agent_eval/`.

## 3. What the agents found that the twin does not yet use

Round 2 found SMHI observed flow (Edsele) and a later permit; round 4 found Edensforsen's historical turbine diversion
(340 m³/s) and a capacity discrepancy (60 vs 71 MW). These are flow and plant facts, not depth, so they did not change
any class today. Only findings about the water level or depth below the plant move P, which is why Olidan is the one
that moved.

## Next

Run the agents on the other 7 uncertain sites, aimed at depth: bathymetry, dredging reports, regulation permits with
dämningsgräns and sänkningsgräns. Each verified finding narrows that site's range the way it did for Olidan; a day of
echo sounding settles what documents cannot.
