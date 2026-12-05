# Shared task for competing research agents

**Task ID:** `H737-SOURCE-COMP-001`  
**Site:** H737 / Edsele kraftverk, Sweden  
**Purpose:** find and document public evidence needed to decide whether the site can be assessed by the hydraulic twin. This is a source-research task, not a hydraulic calculation.

## Instructions (give exactly the same prompt and time budget to every agent)

Research the site independently. Prefer primary sources (court, operator, SMHI, Lantmäteriet, municipality, official mapping authorities). For each factual claim:

- state the claim and classify it as `direct`, `inference`, or `unknown`;
- provide confidence from 0 to 1;
- provide the direct URL, publisher, page/section/table locator, access date, and a short paraphrase of what it supports;
- distinguish a source's explicit statement from your inference;
- distinguish an application/request from a final permit or current operating condition;
- never treat a named hydrological point as a verified tailrace coordinate unless the source establishes that identity;
- say what you searched for but did not establish, and why.

Cover what the public sources establish about:

1. site identity, river and catchment labels;
2. powerhouse, dam and tailrace/outlet location;
3. upstream/downstream controls and relevant water levels;
4. bathymetry, cross-sections, bed levels and roughness for a candidate reach;
5. measured, modeled and operator flow/level data, their time resolution, provenance and reach match;
6. operating and legal limits, including whether a cited value is proposed or in force.

Return JSON conforming to `report.schema.json`. Do not coordinate with other agents. Do not edit the site data. A result can be a defensible unknown; do not fill gaps by guessing.
