# Round 4: H757 Edensforsen blind source contest

H757 was chosen from the local site set and was not used in prior contests. The shared task and three benchmarks were frozen and hashed before the two research agents started. Agents received the same task and baseline but not the preregistered benchmark file.

## Reproduction

1. Verify `H757/task.md.sha256` and `H757/preregistered_benchmarks.json.sha256`.
2. Inspect the returned reports in `H757/raw/` and run metadata in `H757/run_manifest.json`.
3. Review the independently opened source judgments in `H757/claim_verification.json`.
4. Recompute the registered composite with:

   `python3 agent_eval/round4/score_round4.py --root agent_eval/round4 --output agent_eval/round4/H757/scorecard_full_round4.json`

The score combines claim support, topic coverage, handling of unknowns, preregistered benchmark recall, and confidence calibration using the registered weights. The score is a pilot comparison for this site only; it is not evidence that one agent is generally superior, and it does not validate the hydraulic model.

## Interpretation notes

- VISS describes the approximately 2 km natural channel as having no minimum flow and no fishway, then lists ecological measures assessed as needed. Its table also marks the Edensforsen measures “NEJ” in a framework for less stringent environmental objectives because of significant production/regulation effects. Keep these contexts together; neither is a replacement for the operative permit.
- The 340 m³/s figure is a historical nominal turbine-diversion amount from the 2010 upgrade ruling. The benchmark audit gave partial credit because the agents cited the original ruling rather than the later court decision used in the preregistration. The numerical finding itself is supported by the original ruling.
- The local project record lists plant capacity as 60 MW; the county action plan’s plant table lists 71 MW and 322 GWh/year. Treat that as a source discrepancy until its date/definition is reconciled.
- The local daily S-HYPE series is a modeled flow series, not verified turbine telemetry. Neither agent established a surveyed outlet coordinate or current surveyed tailrace geometry.
