# H737 source-research contest — round 2

Two fresh agents received the same task and baseline (H737 SUBID 14633). Neither saw the registered benchmark file. The four benchmarks and weights were saved and SHA-256 hashed before either agent started. A separate verifier received both completed reports and checked their source claims. Exact base-model versions and measured time limits were not recorded, so this compares these reports and research workflows, not model performance.

## Reproduce the normalization and score

From the `agent_eval` directory:

```bash
python3 round2/normalize_round2.py
python3 score_agent_reports_round2.py \
  --reports round2/agent_a.json round2/agent_b.json \
  --verification round2/verification_round2.json \
  --output round2/scorecard_round2.json
```

The raw agent report captures are in `round2/raw/`. The normalized files retain every claim and unknown while converting their field names to the common contract. The verifier decisions and per-claim audit notes are in `round2/verification_round2.json`.

## Result

The composite scores are effectively tied: agent B 0.8252; agent A 0.8236. B found the SMHI observed Edsele series and the secondary counsel report of a later permit. A had higher claim support (0.9333 vs 0.8077) and covered all six requested topic categories. Both found the 14999 vs 14633 discrepancy and left the exact mapping unresolved. SMHI also says SVAR2022 renumbered subareas, which may explain the difference but does not establish how the two IDs map to this reach. Both missed the 2003 flood-mapping cross-section lead. Do not treat this two-agent, one-site result as proof of a generally better agent.

Weights were fixed before the agents ran: claim support 45%, topic coverage 15%, appropriate unknown handling 15%, benchmark recall 25%; a 10% calibration adjustment uses 1 minus Brier score. The benchmark file and its hash are in the parent directory (`preregistered_H737_round2.json` and `.sha256`).

The verifier could not locate the official March 2026 judgment or appeal/finality record. The applicant's counsel reports a grant; keep that as secondary evidence until the official judgment is obtained.
