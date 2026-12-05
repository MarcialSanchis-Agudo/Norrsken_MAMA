# Feedback loop: Block 3/4 tell Blocks 1 and 2 what to fetch, and competing agents fetch it

Added 2026-12-04, about 22:55. New files only: `ledger/feedback.mjs`, `ledger/feedback_agents.json`,
`ledger/agents/*.py`, `ledger/test_feedback.mjs`. `ledger.mjs` is unchanged; the loop uses its exported
functions and the same evidence chain.

```
Block 3/4 result ──> refine.<input> needs     (assumed inputs that carry information about the class, ranked by bits)
                 ──> competing agents         (every runnable agent for that input proposes: evidence "proposal.<input>")
                 ──> judge, fixed rule        (decision: evidence "refine.<input>")
                 ──> evidence "measure.agents.<input>" {value, sd}   (priors.json is never edited)
                 ──> ledger.mjs run           (state changed: Block 3 reweights the draws, as for any measurement)
                 ──> sites/<id>/feedback.json (what is left, for Blocks 1 and 2 and the field team)
```

## Judge (ledger/feedback_agents.json, not tuned)

- **Grade** = (kind: observation > model > assumption, then directness: direct > proxy).
- **agreed:** two or more agents, all agree. Observation with sd 0.05, so in effect fixed.
- **single_source:** only one agent answered. The observation's sd gives a 9:1 likelihood ratio: 0.9 from a
  50/50 prior.
- **contested:** the highest-grade proposals agree and a lower-grade one does not. Same 9:1 weighting on the winner.
- **unresolved:** the highest-grade proposals disagree. Nothing is accepted, and the measurement that resolves the
  input is escalated.

## Commands

```bash
node ledger/feedback.mjs needs   --site H716      # what Block 3/4 say is worth refining, and who can
node ledger/feedback.mjs loop    --site H716      # compete, write back, rerun the model, write feedback.json
node ledger/feedback.mjs survey                    # every site, reservoir_control; writes only sites/feedback_survey_*.json
node --test ledger/test_feedback.mjs               # 8 tests; ledger/test_ledger.mjs still 10 of 10
```

## Agents now

| Agent | Input | Grade | Runs here |
|---|---|---|---|
| `nap_levels` | reservoir_control | model, direct (Länsstyrelsen permitted levels and heads) | yes |
| `shype_topology` | reservoir_control | model, proxy (S-HYPE lake flag below the plant) | yes |
| `reach_from_osm` | w_scale | model, direct | only with `FEEDBACK_ALLOW=network:openstreetmap` (the Mac) |
| block1 / block2 / field_team | the rest | human | listed in the work list |

**To register a Block 1 or 2 script as a competing agent:** add it to `feedback_agents.json` with `proposes`,
`directness` and `command`. It must print one JSON line:
`{"input": ..., "value": ..., "kind": ..., "source": ..., "by": ...}`, with `value` null to abstain.

## First real run: Sollefteå (H716), 2026-12-04

| Step | Result |
|---|---|
| Refine needs | depth 0.131 bits, reservoir_control 0.114 bits (19 % of class entropy), shape 0.022, ... |
| Competition on reservoir_control | `nap_levels` 0 (last plant, about 1 m above the sea datum), `shype_topology` 0 (no lake below): agreed, fixed 0 |
| Model rerun (ledger) | p_suitable 0.1462 -> 0.0172, still unsuitable; pressure-logger gain drops to 0; the echo sounder now carries 53 % |
| Work list left | depth 20.6 %, bed slope 17.0 %, shape 10.7 %, roughness 2.0 %: all field (echo sounder first) |

## Survey of all sites (reservoir_control)

Agreed:
- reservoir: H361, H402, H533, H697, H757;
- free: H716.

Contested (levels say reservoir, S-HYPE says no lake): H326, H385, H617, H766. The levels win at 0.9.

Single source (S-HYPE only): H162, H395, H676, H737 lean reservoir; H3287, H336, H482 lean free.

Block 1 can copy these into `site.json` `downstream_control`. Contested and single-source sites are the ones where
a map check (or a pressure logger) is worth the time.

## Revision 2026-12-05 (after the blocks 3–5 round: measurements live only in the evidence log)

- An accepted value is now an observation, `measure.agents.<input>` with `{value, sd}`, in the format
  `hk/contract.py observations()` reads. `priors.json` stays as Blocks 1 and 2 wrote it, so Filip's bridge can
  rewrite it without erasing an agent decision.
- `refine` needs skip inputs that already have an observation, and read Filip's kind aliases (measured, derived).
- `survey` compares the agents' value with `site.json` `downstream_control` and flags a conflict.
- H716 migrated: `reservoir_control` was removed from `priors.json` (identical to the pre-loop file otherwise),
  the competition was rerun (agreed, 0), and the ledger reweighted 50,101 effective draws. p_suitable is 0.0168,
  against 0.0172 by the old fixed-prior path, a difference within Monte Carlo noise.
- Tests: `ledger/test_feedback.mjs` 9 of 9. New: Block 3's reweighting gives about 1 (agreed) and 0.9 (contested)
  from a 50/50 prior. Python's `contract.observations` reads the decision. `priors.json` is byte-identical after a
  decision.
