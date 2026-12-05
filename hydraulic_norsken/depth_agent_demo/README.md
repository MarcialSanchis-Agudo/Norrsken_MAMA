# Depth agent demo: Olidan (H517), 2026-12-05

Copies of the fork's code and of sites/H517 only. The fork itself (Norrsken_MAMA_fork) was NOT changed.
The demo copies add one measurement type to measurement_catalogue.json (`document_depth`, resolves d_mean_m),
so a depth stated in a document can be logged; the fork's catalogue has no such entry.

Source read: Trafikverket/Sjöfartsverket, "Slussar i Trollhätte kanal", tillståndsansökan, bilaga B teknisk beskrivning (2025),
https://bransch.trafikverket.se/contentassets/e3ea2132fce34c0c87dd532d3420acfc/bilaga_b_teknisk_beskrivning.pdf
- Table 3 p. 21, water levels below the locks (RH2000): NVY +7.25 m, LVY +6.88 m, HVY +8.20 m.
- p. 22 and 60: planned adjusted fairway, minimum depth 6.3 m; p. 43: minimum width 33 m.
- p. 26: the existing lock flight joins Göta älv about 2 km downstream of Olidan; p. 21: the new lock entrance is just
  downstream of Olidan. The depth is a PLANNED dredged condition, not the present river.
Read through a web-fetch summary of the PDF (first 100,000 of 185,088 characters), not page by page.

| Case | Folder | Inputs changed | p_suitable | Class |
|---|---|---|---|---|
| Baseline (fork, 10:30) | fork sites/H517 | none | 0.0838 | unsuitable |
| Depth only (planned fairway) | ./sites/H517 (first run) | d_mean_m 6.5 +- 0.4 | 0.0898 | unsuitable |
| Levels only (documented) | caseL | reservoir_control 1, pool_drop_low_m 0.37 +- 0.1 (observation) | 0.3807 | uncertain |
| Levels + planned depth | caseLD | both, depth as its own measurement (assumption) | 0.9651 | suitable |

Note: ./sites/H517 has both entries under one measurement type; the twin applies only the latest, so its last run
equals caseL. Use caseLD for the combined case.
Caveats: a turbine cannot sit inside a shipping fairway; whether the 6.3 m channel falls inside the first 1 km below
Olidan's outlet is not confirmed; net-energy flag remains net loss (hypothesis).
