# Shared independent research task

Task ID: H326-SOURCE-R6
Site: H326 / Forsmo Forsmo Hydroelectric Power Plant Sweden - Forsmo Hydroelectric Power Plant Sweden
Shared project baseline to verify:

```json
{
  "river": "Ångermanälven",
  "outlet": {
    "lat": 63.266912,
    "lon": 17.204441,
    "source": "JRC plant point, NOT the tailrace outlet"
  },
  "plant": {
    "P_MW": 155.0,
    "type": "HDAM",
    "head_m": null,
    "annual_GWh": 753.0
  },
  "downstream_control": null,
  "flow": {}
}
```

Research this site independently using public sources, prioritizing primary official sources. This is source research, not a hydraulic calculation. Do not inspect other agent-evaluation files, do not edit project data, and do not coordinate with the other agent. Use public web search and open cited sources directly.

Cover site and river identity; powerhouse/dam/tailrace path; upstream and downstream controls/levels; bed geometry, bathymetry and cross-sections; measured, modeled and operator flow/level data including resolution and provenance; and current versus historical operating/legal conditions. Check the baseline instead of treating it as ground truth. Never infer that a JRC plant coordinate or hydrological point is a tailrace coordinate unless a source says so. Distinguish application requests, agency comments/recommendations and operative judgments.

For every factual claim return a stable ID, topic (river_location, tailrace_outlet, downstream_control, water_levels, geometry_bathymetry, flow_operations), claim text, status (direct, inference, unknown), confidence 0–1, and source URL, publisher, title, access date, page/section locator, and short supporting paraphrase. List unknowns with stable IDs, topic, search attempt and why unresolved. Do not guess. Return one JSON object with task_id H326-SOURCE-R6, agent_id, run_id, model_or_tool if known, claims[], unknowns[], and method_note.

Numbers the project needs (give each in the claim's `values` list with its unit, only when the cited source states it): head_m (fallhöjd), turbine_max_flow_m3s (utbyggnadsvattenföring), installed_MW, mean_flow_m3s, downstream_control_is_reservoir (1 if the river below the outlet is the next plant's reservoir, 0 if it flows freely), downstream_reservoir_damningsgrans_m and downstream_reservoir_sankningsgrans_m (the legal high and low water levels of that reservoir, in the height system the source uses; name it in the unit), outlet_lat and outlet_lon (only for the tailrace outlet itself, never the plant point). Search for the water-court judgment (vattendom) of the next plant downstream for its dämningsgräns and sänkningsgräns.
