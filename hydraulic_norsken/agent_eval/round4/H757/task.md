# Shared independent research task

Task ID: H757-SOURCE-COMP-001
Site: H757 / Edensforsen
Shared project baseline to verify:

```json
{
  "river": "Ångermanälven",
  "subid": 15508,
  "outlet": {
    "lat": 63.690491,
    "lon": 16.872475,
    "source": "JRC plant point; not a verified tailrace outlet"
  },
  "flow": {
    "Q_mean_m3s": 184.97,
    "Q50_m3s": 180.25,
    "resolution": "daily; project file spans 2010-01-01 to 2024-12-31; marked model/S-HYPE"
  }
}
```

Research this site independently using public sources, prioritizing primary official sources. This is source research, not a hydraulic calculation. Do not inspect other agent-evaluation files, do not edit project data, and do not coordinate with the other agent. Use public web search and open cited sources directly.

Cover site and river identity; powerhouse/dam/tailrace path; upstream and downstream controls/levels; bed geometry, bathymetry and cross-sections; measured, modeled and operator flow/level data including resolution and provenance; and current versus historical operating/legal conditions. Check the baseline instead of treating it as ground truth. Never infer that a JRC plant coordinate or hydrological point is a tailrace coordinate unless a source says so. Distinguish application requests, agency comments/recommendations and operative judgments.

For every factual claim return a stable ID, topic (river_location, tailrace_outlet, downstream_control, water_levels, geometry_bathymetry, flow_operations), claim text, status (direct, inference, unknown), confidence 0–1, and source URL, publisher, title, access date, page/section locator, and short supporting paraphrase. List unknowns with stable IDs, topic, search attempt and why unresolved. Do not guess. Return one JSON object with task_id H757-SOURCE-COMP-001, agent_id, run_id, model_or_tool if known, claims[], unknowns[], and method_note.
