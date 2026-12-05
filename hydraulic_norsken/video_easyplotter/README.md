# Files for the EasyPlotter video (built 2026-12-05 12:45 from Norrsken_MAMA_fork)

All coordinates in km, transverse Mercator about 15.5°E 62.5°N (geo_map.py), so Sweden keeps its shape.
Set equal axis scaling in EasyPlotter if the option exists; otherwise size the plot tall (about 1 : 1.6).

| File | Plot as | Columns |
|---|---|---|
| coastline_sweden_km.csv | Line, thin grey; empty rows are gaps between outlines | x_km, y_km |
| sites_dropped.csv | Scatter, small light grey | x_km, y_km |
| sites_candidate_not_run.csv | Scatter, hollow or dark grey | x_km, y_km |
| sites_unsuitable.csv | Scatter, red | x_km, y_km |
| sites_uncertain.csv | Scatter, amber, larger | x_km, y_km |
| sites_all.csv | Scatter coloured by p_suitable (alternative to the four files) | x_km, y_km, p_suitable |
| olidan_before_after.csv | Bar | step, p_suitable (also depth, velocity) |
| olidan_next_measurement.csv | Bar | measurement, share_of_uncertainty_pct |

Counts at build time: 147 Swedish plants; 107 passed stage A (after step 21), 30 run through the twin:
22 unsuitable, 8 uncertain (Olidan now among them), 0 suitable; 77 candidates not run; 40 dropped.
Olidan: 8.4 % open data only -> 37.2 % with documented water levels (Trafikverket permit annex B, Table 3)
-> 96.5 % in the scenario with the planned 6.3 m fairway (depth_agent_demo/caseLD; future channel, not present river).
