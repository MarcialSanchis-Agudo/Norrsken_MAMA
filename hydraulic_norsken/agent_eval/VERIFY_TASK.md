# Independent verifier protocol

The verifier must not be one of the competing research agents. Give the verifier the raw reports only after both agents finish. Browse/open every cited source used for scored claims, then check whether the exact evidence supports the scope and wording of the claim.

For each factual claim, record one verdict:

- `supported`: source directly supports the material claim as written;
- `partly_supported`: some material detail is supported, or the claim needs an important qualification;
- `unsupported`: opened source contradicts or fails to support the claim;
- `unverifiable`: source could not be opened or the relevant passage could not be checked.

For each declared unknown, check whether it remains unknown at the stated site/model resolution. Separately build a benchmark set of important facts and sources that a competent report should find. Record `found`, `partly_found`, or `missed` for each agent and benchmark. Explain whether a missed benchmark changes an unknown, claim, or decision. Keep source discovery separate from truth: an agent may cite a true general fact and still miss the more specific site record.

Record the verifier ID, direct source URL, page/section locator, and short reasoning for every judgment. Use the same frozen benchmark set for every report in a contest. For future contests, write and timestamp benchmarks before the agents run, or have a verifier prepare a sealed set from primary sources. Do not change weights after seeing the ranking.

Run the scorer from this directory:

```bash
python3 score_agent_reports.py --reports agent_a.json agent_b.json --verification verification/H737.json --output scorecards/H737.json
```

The pilot weights are claim support 45%, topic coverage 15%, appropriate unknown handling 15%, and benchmark recall 25%; a 10% calibration adjustment is applied from 1 minus Brier score. This is a research-process score only. It does not validate the hydraulic twin or prove an agent is generally better.
