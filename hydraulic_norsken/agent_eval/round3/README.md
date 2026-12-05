# Round 3: independent site-source contest

Two site tasks were registered before the agents started: H336 Ramsele and H716 Sollefteå. Each task has a frozen prompt and benchmark file with a SHA-256 digest. The agents searched public sources independently; the task did not ask for a hydraulic calculation.

## Reproduction

1. Check each site's `preregistered_benchmarks.sha256` against the matching JSON file.
2. Read each site's `task.md` and `run_manifest.json` for the assigned baseline and run metadata.
3. Review the submitted reports under each site's `raw/` directory and the independent claim judgments in `claim_verification.json`.
4. Review the direct-opened benchmark audit in `verification_round3.json`.
5. Recompute the registered composite score with:

   `python3 agent_eval/round3/score_round3.py --root agent_eval/round3 --output agent_eval/round3/scorecard_full_round3.json`

The composite combines claim support, topic coverage, unknown handling, preregistered benchmark recall, and confidence calibration using the preregistered weights. Rankings are within each site task. `score_benchmarks.py` remains available for a benchmark-only view. This small pilot does not establish general agent superiority and does not validate the hydraulic model itself. Exact model metadata may not be exposed by the runner.
