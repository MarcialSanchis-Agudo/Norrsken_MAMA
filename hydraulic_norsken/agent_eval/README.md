# H737 agent research contest (pilot)

Two agents received the same independent source-research task. Reports were then checked by a separate verifier. Structured captures of the completed agent responses are under `raw/`; scorer-ready normalized reports are under this directory. The captures preserve the reported claims, source URLs and unknowns, but are not byte-for-byte conversation transcripts. The normalization adds IDs/topics/evidence metadata.

Run from this directory:

```bash
python3 score_agent_reports.py --reports agent_a.json agent_b.json --verification verification/H737.json --output scorecards/H737.json
```

The score combines claim support (45%), topic coverage (15%), appropriate unknown handling (15%), and recall of four independently established benchmark findings (25%). A 10% calibration adjustment uses 1 minus the Brier score. Scores rank this one-site pilot only; they do not prove a generally superior agent or validate the hydraulic model. The benchmark set was assembled after the initial reports, so use it prospectively for future contests.
