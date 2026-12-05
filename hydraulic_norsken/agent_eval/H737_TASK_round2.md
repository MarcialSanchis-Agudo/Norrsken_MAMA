# Shared research task — round 2

**Task ID:** `H737-SOURCE-COMP-002`
**Site:** H737 / Edsele kraftverk, Sweden.
**Common project baseline:** H737 currently uses S-HYPE SUBID 14633. Treat that as a value to verify, not as ground truth.

Research independently using public sources, prioritizing primary sources: Swedish Courts, SMHI, the operator, Lantmäteriet, municipality records, and official mapping agencies. This is source research, not a hydraulic calculation. Do not inspect local agent-evaluation files or coordinate with other agents. Do not edit project data.

Find what the evidence establishes about (1) local river/site identity versus catchment labels; (2) powerhouse, dam and actual tailrace/outlet; (3) upstream/downstream controls and water levels; (4) bathymetry, cross-sections, bed levels and roughness; (5) measured, modeled and operator flow/level data, their time resolution, provenance and reach match; and (6) operating limits and legal status. Explicitly identify useful source leads and limitations. Distinguish application requests from final/current permit conditions. Never identify a hydrological inventory point as the tailrace unless a source establishes that.

For every factual claim return: stable claim ID, one of the topics `river_location`, `tailrace_outlet`, `downstream_control`, `water_levels`, `geometry_bathymetry`, `flow_operations`; claim text; status `direct`, `inference`, or `unknown`; confidence 0–1; and at least one source with URL, publisher, title, access date, page/section locator, and short supporting paraphrase. List unresolved questions separately with stable IDs, topic, what you searched, and why unresolved. Do not guess.

Return a single JSON object with `task_id`, `agent_id`, `run_id`, `model_or_tool` if known, `claims`, and `unknowns`, conforming to `report_round2.schema.json`. If you cannot access that file, follow the field requirements above.
