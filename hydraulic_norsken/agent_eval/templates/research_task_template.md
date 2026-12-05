# Shared task for competing research agents

**Task ID:** `<TASK_ID>`  
**Site:** `<SITE_ID> / <SITE_NAME>`  
**Shared baseline to verify:** `<BASELINE_FIELDS>`

Independently research the site using public sources, prioritizing primary official sources. This is a source-research task, not a hydraulic calculation. Do not inspect other agent-evaluation files, do not edit the project data, and do not coordinate with other agents.

For every factual claim, provide a stable ID, topic, claim text, status (`direct`, `inference`, or `unknown`), confidence from 0 to 1, and each supporting source's URL, publisher, title, access date, page/section locator, and short supporting paraphrase. Distinguish source statements from inference. Do not infer the tailrace from a hydrological station/inventory point unless a source establishes the match. Distinguish an application request from an operative decision. List unresolved questions separately with stable IDs, search attempts, and why they remain unresolved. Do not guess.

Cover site/river identity, outlet, controls and levels, geometry/bathymetry, flow data and provenance, and operating/legal conditions. Return JSON matching `report.schema.json`. Each agent must receive this same task text, baseline, tool access, and deadline in a fresh isolated context.
