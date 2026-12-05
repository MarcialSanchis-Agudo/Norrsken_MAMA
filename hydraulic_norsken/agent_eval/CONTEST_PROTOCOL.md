# Agent research contest protocol

This protocol prepares research agents to search; it does not delegate hydraulic design or accept unverified evidence into the twin.

## Roles

1. **Research agents (at least two):** work independently from the same prompt and baseline. They find sources and label each statement as direct, inference, or unknown. They do not edit site data or view one another's reports.
2. **Verifier (separate agent):** receives both raw reports after submission. It opens each cited source, checks claim scope and locator, evaluates declared unknowns, and grades a benchmark list fixed before the agents start.
3. **Integrator:** resolves disagreements and moves only verified evidence into the site evidence ledger. A score alone never updates physics inputs or class labels.

## Before launch

- Select one site and state the local values that need checking (for H737: current project SUBID 14633).
- Freeze one shared task prompt, output schema, time limit, tools available, and base model/version. Record those in a run manifest.
- Prepare a source-backed benchmark set and scoring weights before agent launch. Save its SHA-256 hash. Keep the benchmark answers hidden from the research agents.
- Start fresh isolated contexts; give each agent identical task content and the same deadline. Do not share intermediate findings.

## After reports arrive

- Save raw reports before changing their structure. Normalize only field names and metadata; keep claim text intact.
- The verifier opens every source cited for a scored claim. Record verdict, URL and locator. Separate a source-discovery miss from an incorrect claim.
- Check whether unknowns remain unknown at the model's resolution. Do not penalize a careful unknown just because a secondary lead exists; record the lead separately.
- Run the scorer. Review close rankings manually and report the individual metrics and material misses, not just the composite.
- Add evidence to the site ledger only after the verifier review. Keep unresolved data as unknown and preserve its source trail.

## Provisional readiness gate

Use at least three different sites before comparing agent versions or scaling the workflow. Suggested initial gates are: every factual claim has a source and locator; no unsupported critical claim; at least 80% benchmark recall; at least 90% appropriate-unknown score; and all legal, level, geometry and outlet claims have a verifier disposition. Treat these thresholds as provisional until the team accepts them. A high score is not a hydraulic-model validation.

## Reproduction

For the completed H737 round 2, see `round2/README.md`. The raw reports, verifier judgments, fixed benchmarks, hash, normalizer, scorer and scorecard are all saved in this folder.

## Reusable templates

Copy `templates/research_task_template.md` for the shared assignment, `templates/verifier_task_template.md` for the independent review, and `templates/run_manifest_template.json` for model/tool/time records. Replace placeholders before launch and hash the final task prompt and benchmark file.
