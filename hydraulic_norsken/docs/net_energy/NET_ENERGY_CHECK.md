# Net-energy hypothesis against the literature

Written 2026-12-04, 20:35. Owner: `docs/net_energy/`. No file outside this folder was changed except the section
appended to `VERIFICATION.md`.

Scripts (run from the repository root, Python 3.10.12, numpy 2.2.6, scipy 1.15.3, sympy 1.14.0, in Claude's Linux
sandbox on this computer):

| Script | Result | Output |
|---|---|---|
| `verify_tseng_musa.py` | 14 pass, 0 fail | `verify_tseng_musa.out.txt` |
| `verify_net_energy_sensitivity.py` | 2 pass, 0 fail | `verify_net_energy_sensitivity.out.txt` |

Since the 20:45 review notes in `VERIFICATION.md`, net energy is a flag beside the class, not a criterion; the
ratio in `hk/montecarlo.py` (line 174) is unchanged and is what is checked here.

Every number below appears in one of the two output files unless it is marked NOT VERIFIED.

## What was read

| Source | Access | How it was used |
|---|---|---|
| Tseng & Musa, Renewable Energy 238 (2025) 121916 | **Full text read**, all 15 pages, from the open copy the authors posted as the EGU26-13125 supplement (presentations.copernicus.org). Read on screen; no file kept | Eqs. 4, 7, 9, 10, 11, 12, 13, 15; Tables 1 and 2; Figs. 5, 6, 7, 11 and the text quoting them |
| Garrett & Cummins, J. Fluid Mech. 588 (2007) 243 | **Abstract only.** Paywalled at Cambridge; no open copy found | Only the abstract's end points (useful fraction 2/3 at small blockage, 1/3 near full blockage). Nothing else from this paper is reported |
| Houlsby, Draper & Oldfield (2008), OUEL 2296/08 | **Not read.** The ORA PDF would not open in the browser, and both shells are blocked from the host | The cubic already used in `verify_external.py`, as reprinted in Hunt et al. (arXiv 2408.16705, eq. 14). That reprint was not re-read this session either |

## 1. Same momentum balance, same stage rise, same ratio?

**The balance is the same; the result differs only in how thrust is tied to power.**

- Tseng & Musa's eq. 10 is their eq. 4 (momentum between the turbine and a downstream section at undisturbed depth)
  with the drag of their eq. 9. The rearrangement checks exactly in sympy (check A), and eq. 10 reproduces their
  Table 1 modeled rises to within the table's rounding (0.182, 0.032, 0.655, 0.359 % against 0.18, 0.03, 0.66,
  0.36 %; check B).
- Eq. 10 and the Houlsby cubic (as reprinted) describe the same physical state: one fixes the downstream depth, the
  other the upstream depth. They agree to 8e-12 when C_T B = (3/2) c_p ε (1 + ε) (check C).
- Linearised, eq. 10 gives Δh/h0 = K Fr² / (2 (1 − Fr²)). That is our formula C_T B U² / (2 g (1 − Fr²)) with
  K = C_T B. Their eq. 15 becomes exactly our loss/gain = η C_T / (C_P (1 − Fr²)), with
  **C_T / C_P = (3/2)(1 + ε)** (check E, sympy).

**Where we differ, and why:**

| Item | Tseng & Musa | Ours | Effect |
|---|---|---|---|
| Thrust closure | Thrust from power through their eq. 7, P_CEC / P_diss = 2 / (3 (1 + ε)), attributed to Garrett & Cummins. That gives C_T / C_P = 1.5 at ε → 0 and 1.575 at ε = 0.05. Support-structure drag is neglected (stated in the paper) | C_T 0.8 and C_P 0.35 set independently: C_T / C_P = 2.29 | At the outlet, with η 0.9, ε 0.05, Fr 0.186: loss/gain **1.47** with their closure against **2.13** with ours |
| Velocity at the turbine | Section mean V | `hk/montecarlo.py` places the turbine at the thalweg, which multiplies the ratio by U/u0 (0.853 for a parabola) | Lowers our Monte Carlo ratio by 15 %. The 1.4 to 2.1 quoted in `VERIFICATION.md` leaves this factor out |
| Friction law in the recovery | Chezy, C_f = S/Fr² (eq. 11) | Manning, wide channel | 1 km transmission 0.895 (Chezy) against 0.885 (Manning) at n 0.03, so ours decays about 10 % faster |
| Flow | All discharge through the powerhouse, rectangular uniform channel | Same in the screening formula. The twin itself allows non-uniform reaches and pool control | none |

Our quoted lower bound of 1.4 is their closure at ε → 0. The ideal-disc relation C_T / C_P = 1/(1 − a) gives 1.5 at
the Betz point (a = 1/3) and tends to 1 for a lightly loaded, low-power rotor. That relation is the textbook one,
**NOT VERIFIED** against a source this session. Their closure is therefore an ideal rotor at maximum power, not a
lower bound on real hardware. A real rotor with its structure probably sits between theirs and ours.

**Their own numbers reproduced:** the maximum gain/loss at the dam is 0.775 (text: about 0.78, c_p 0.45, η 0.85),
with the limit 2/3 at η = 1 (check F). The 5 % recovery distances for Fr 0.2, 0.3 and 0.4 are 4801, 2028 and 1058
h0 (text: about 4800, 2000 and 1000). Break-even falls at 235 to 321 h0 for ε 5 to 20 % (their Fig. 6b, read off
the figure as about 230 to 330; check G).

**A discrepancy in the paper:** for the two case studies (Table 2), their eqs. 11 and 12 give 5 % recovery at
7487 h0 (71.7 km, Wanapum) and 719 h0 (4.2 km, Priest Rapids). The text says the loss is zero at about 3000 h0
(28.74 km) and 300 h0 (1.74 km). At those distances about 30 % of the rise still remains under their own equations
(check H, recorded, not pass/fail). Break-even comes out at 7.6 km (Wanapum) and 0.74 km (Priest Rapids). Read off
their Fig. 11, break-even sits near 800 and 120 h0, which is consistent with these values, but the figure reading is
approximate. The cause was not found. Do not quote the paper's 1.74 km and 28.74 km as "no loss" distances.

Wanapum (h0 9.6 m, V 1.51 m/s, Fr 0.16, S 1.3e-4) is the published case closest to SeaPattern's thresholds.

## 2. What siting distance or channel condition makes net energy positive

In a uniform, friction-controlled reach, net energy turns positive beyond **x_be = L ln R0**, where
L = 3 h (1 − Fr²) / (10 S0) is the Manning decay length (Tseng & Musa's Chezy form uses 3 in place of 10/3).

At SeaPattern's threshold conditions (h 5 m, U 1.3 m/s, Fr 0.186, normal depth, blockage 5 %; full nonlinear
integration, `verify_tseng_musa.out.txt` section I):

| n (S0) | Tseng & Musa closure (R0 1.47) | Ours (R0 2.13) |
|---|---|---|
| 0.025 (1.2e-4) | 4.5 km (Manning), 5.0 km (Chezy) | 8.9 km, 9.9 km |
| 0.030 (1.8e-4) | 3.1 km, 3.5 km | 6.2 km, 6.9 km |
| 0.035 (2.4e-4) | 2.3 km, 2.6 km | 4.5 km, 5.0 km |

With the turbine at the thalweg (factor 0.853), the range shortens to 1.0 to 7.0 km over n 0.025 to 0.040
(sensitivity section 3). The stage rise itself is small, 2.5 to 3.6 mm at 5 % blockage, but it costs the plant
1.5 to 2 times what the turbines make.

**So inside the first 1 km, a uniform reach is net negative under both closures.** What changes that:

1. **A steeper reach at the same depth and velocity.** At S0 = 1e-3, L is 1.4 km and break-even falls between 0.55
   and 1.1 km. At 2e-3 it falls between 0.28 and 0.55 km. Tseng & Musa reach the same conclusion: steeper, higher-Fr
   tailraces recover faster.
2. **A hydraulic control between the outlet and the turbines**: a riffle, sill, weir or critical section. A
   subcritical rise cannot pass through it, so T falls to about 0 and the turbine output is net gain. The twin
   already handles this (`hk/backwater.py` sets transmission to 0 through a critical station). Neither paper treats
   it; this is our inference, not a literature result.
3. **Not a pool.** If the reach is the head of the next reservoir, transmission from 1 km rises to 0.92, 0.95, 0.97
   and 0.99 for a pool 0.5, 1, 2 and 4 m above normal depth. The velocity at the turbine drops to 1.18, 1.08, 0.93
   and 0.72 m/s, below the 1.3 m/s criterion (sensitivity section 1). A pool-controlled reach fails twice. Many
   Swedish reaches below a plant are the head of the next reservoir, so this case matters. Which reaches are pool
   controlled is **NOT VERIFIED** (Block 1 data).

With every favourable assumption at once (ideal max-power rotor, thalweg placement, n 0.040, η 0.85, Fr 0.1), the
ratio at 1 km is 0.93: barely net positive, and the 1 km gain is then about 7 % of turbine output. With the other
baseline values, R < 1 at 1 km needs C_T / C_P below 1.42, which no rotor operating at maximum power reaches
(ideal 1.5).

## 3. Which assumptions matter most

One at a time, ratio at 1 km, baseline 1.61 (sensitivity section 2; ranges are assumptions):

| Assumption | Range tried | R at 1 km | Swing, ln |
|---|---|---|---|
| **C_T / C_P** (C_T 0.8 and C_P 0.35 act only through their ratio) | 1.575 (ideal, their closure) to 2.71 | 1.11 to 1.91 | **0.54** |
| **Transmission T** (uniform channel, full transmission) | 0.80 (n 0.040, free) to 1.00 (pool) | 1.46 to 1.82 | 0.22 |
| Turbine at thalweg or at mean velocity | U/u0 0.853 to 1 | 1.61 to 1.88 | 0.16 |
| Plant efficiency η | 0.85 to 0.95 | 1.52 to 1.70 | 0.11 |
| Froude number | 0.1 to 0.3 | 1.57 to 1.71 | 0.08 |

- For the ratio at a given distance, **C_T / C_P matters most**: the two coefficients only enter as their ratio,
  and the plausible range moves R by about 70 %.
- For the distance and the yes/no answer, **the uniform-channel and full-transmission assumptions matter most**.
  Within uniform friction control the swing is moderate. Across reach types it is categorical: a control section
  gives T ≈ 0 (net positive anywhere), and a pool gives T ≈ 1 (never net positive in 1 km). Bed slope sets L, and
  break-even scales with L (4.6 to 11.7 km for n 0.040 to 0.025).
- η and Fr are second order.
- One assumption is shared with Tseng & Musa and not tested by either: all flow passes the powerhouse. Spill or
  bypass flow changes both Q in the loss and the velocity at the turbine. **NOT VERIFIED.**

## 4. For SeaPattern

**Paragraph.** A turbine row in a river slows the flow and raises the water just upstream of it by a few millimetres.
If that rise travels back to the power station's outlet, the station loses head. The station converts its head to
electricity at about 90 %, while the turbines capture only part of the energy they take from the flow. So in that
case the station loses 1.5 to 2 times what the turbines produce. This is the same one-dimensional momentum balance
Tseng & Musa (2025) use for tailraces, and we reproduce their published numbers. In a uniform river reach about
85 to 92 % of a rise 1 km downstream still reaches the outlet. Net gain then needs roughly 2 to 10 km of distance,
depending on roughness and rotor loading. Within the first kilometre, net gain needs one of two things: a reach
at least about 1 in 1000 steep, or a natural control between the outlet and the turbines (a rapid, riffle or sill)
that stops the rise from travelling upstream. A reach that is the head of the next reservoir is the worst case. This
is a model result. It has not been checked against any measurement, and the size of the effect depends most on your
rotor's thrust-to-power ratio and on the reach between the turbines and the outlet.

**The one question.** *At a site where your turbines already run below a power station, has anyone logged the
station's tailwater level (or its output at fixed flow) with your turbines on and off, and how far upstream was the
outlet, with or without a rapid or sill in between?*

If they cannot answer that, the next most useful thing is their rotor's thrust and power coefficients at its
operating point, because C_T / C_P is the largest lever in the ratio.

## NOT VERIFIED

- Garrett & Cummins (2007): everything except the abstract's end points, including the form of eq. 7 between
  ε = 0 and 1 and its stated validity (Tseng & Musa cite Polagye for ε < 0.2, Fr < 0.4).
- Houlsby, Draper & Oldfield (2008): the original report. Only the reprinted cubic was used.
- Values read off Tseng & Musa's figures (Fig. 6b break-even about 230 to 330 h0; Fig. 11 break-even about 800 and
  120 h0).
- Why Tseng & Musa's case-study "zero loss" distances are 2.4 to 2.5 times shorter than their equations give.
- The ideal-disc relation C_T / C_P = 1/(1 − a), and the C_T and C_P ranges for real rotors. These are assumptions;
  no rotor data was read.
- Whether any Swedish reach in the screen is pool-controlled, friction-controlled or has a control section.
- Any field measurement of a turbine-induced rise reaching a plant. None was found or read.

## Follow-up (2026-12-04, 20:45): what we found without SeaPattern

Script: `verify_reach_and_rotor.py` (3 of 3 pass), output `verify_reach_and_rotor.out.txt`.

**Reach type, Ångermanälven main stem.** Source: Länsstyrelsen Västernorrland, *Bilaga 1, Information om
anläggningarna, Ångermanälven och Vojmån* (2024-06-14). Values were extracted from the PDF by a fetch tool, with
section numbers. The pages were not viewed by eye.

The test: a plant's tailwater is roughly its reservoir's regulated maximum level (DG) minus its head. That is
compared with the next plant's DG and regulation amplitude.

| Plant (screen id) | Tailwater ≈ DG − head | Next reservoir DG | Gap | Reach below the plant |
|---|---|---|---|---|
| Edensforsen (H757) | 182.50 m | Långbjörn 182.00 m | +0.50 m | head of next reservoir |
| Långbjörn (H533) | 148.00 m | Lasele 148.20 m | −0.20 m | head of next reservoir |
| Lasele (H361) | 94.20 m | Nämforsen 94.00 m | +0.20 m | head of next reservoir |
| Nämforsen (not screened) | 72.00 m | Moforsen 71.50 m | +0.50 m | head of next reservoir |
| Moforsen (H385) | 43.40 m | Forsmo 43.40 m | 0.00 m | head of next reservoir |
| Forsmo (H326) | 10.40 m | Sollefteå 10.25 m | +0.15 m | head of next reservoir |
| Sollefteå (H716) | 1.05 m (RH00) | none (sea) | about 1 m to sea level | low-gradient reach to the sea; distance NOT VERIFIED |

Every gap is smaller than the next reservoir's regulation amplitude (1.0 to 1.6 m). The main stem is a staircase:
each plant discharges into the head of the next reservoir. For five of the screened sites, that puts the reach in
the pool-controlled case. Transmission from 1 km is 0.92 to 0.99, and velocity tends to fall below 1.3 m/s
(sensitivity section 1). Same document, for Block 1: the natural channel below Forsmo is dry for about 1.5 km, and
the original channels below Lasele, Nämforsen, Edensforsen and Långbjörn are dry or nearly dry. The turbine water
leaves elsewhere, which confirms that JRC points are not the outlets.

Not checked: the Faxälven and Fjällsjöälven sites (H3287, H336, H737, H162 and others) and the remaining screened
sites. The tailwater estimate assumes the headwater at DG; within the regulation amplitude this does not change the
verdict.

**Measured rotor ratio.** Source: Gaurier et al. (2020), *MaRINET2 tidal energy round robin tests*,
J. Mar. Sci. Eng. 8, 463, Table 5, read on screen. A generic 0.724 m horizontal-axis tidal rotor was tested at its
maximum-power tip speed ratio (about 4) in three facilities at 0.8 and 1.0 m/s, with thrust measured on the rotor.
C_T / C_P = T U / P ranges from 1.98 to 2.12 (mean 2.03), with C_P 0.42 to 0.51 and C_T 0.84 to 1.01. The real
speeds were at least 2 cm/s above nominal, so these ratios are about 2 to 3 % low.

This is a generic tidal rotor, not SeaPattern's turbine, and it excludes support drag.

| C_T / C_P | Loss/gain at outlet | Pool reach, T 0.92 to 0.99 | Break-even, uniform reach, n 0.025 to 0.035 |
|---|---|---|---|
| 1.58 (Tseng & Musa ideal) | 1.47 | 1.35 to 1.45 | 4.5 to 2.3 km |
| **2.03 (measured mean)** | **1.89** | **1.74 to 1.87** | **7.5 to 3.8 km** |
| 2.29 (ours) | 2.13 | 1.96 to 2.11 | 8.9 to 4.5 km |

(These leave out the thalweg factor 0.853 that `hk/montecarlo.py` applies; with it each ratio is 15 % lower.)

**What this leaves for SeaPattern.** The measured ratio is close to our assumption, and the main-stem reaches are
pool controlled. So, if the 1D model holds, turbines within 1 km of these plants cost the plants more than they
produce: about 1.7 to 1.9 times, or about 1.5 to 1.6 with the thalweg factor. The only thing that can overturn this
is a measurement, and only SeaPattern or the plant owner can have one. The question stands, narrowed to: *have you
measured the tailwater or plant output with your turbines on and off, and was the resolution good enough to see a
few millimetres?* Their own C_T / C_P is now a refinement, not a gap.

## Follow-up 2 (2026-12-04, 20:57): reach type for every screened site

Same script, now 4 of 4 pass. Same source (Länsstyrelsen Bilaga 1, Ångermanälven och Vojmån, sections 7 to 26)
plus Länsstyrelsen Västernorrland, *Att definiera god ekologisk potential, särskilt nedre Faxälven*, for Faxälven.
Values were extracted by a fetch tool, not viewed by eye. This table supersedes the "Not checked" line above.

| Site | Reach below the plant | Basis |
|---|---|---|
| H766 Stenkullafors | head of Åsele reservoir (gap −0.50 m; the head is given to the metre) | DG − head vs next DG |
| H617 Hällby | head of Gulsele reservoir (−0.20 m) | same |
| H697 "Hallby Gulsele", taken as Gulsele from name and coordinates | head of Degerforsen reservoir (0.00 m); tailrace outlet 4.4 km below the dam | same |
| H757 Edensforsen, H533 Långbjörn, H361 Lasele, H385 Moforsen, H326 Forsmo | head of the next reservoir (+0.50, −0.20, +0.20, 0.00, +0.15 m) | same |
| H402 Stalon | discharges into Lake Malgomaj (Kultsjön DG − 199 m = 343.21 m against Malgomaj DG 343.5 m) | same |
| H716 Sollefteå | last plant; about 1 m of fall to the sea, 52.6 km away in a straight line | see below |
| H3287 "Faxälven", probably Hjälta (82 m, matching the JRC 82 m dam height) | probably into Sollefteå's reservoir: Sollefteå names Hjälta as an upstream station. Levels not checked | inference |
| H162 Kilforsen | probably into Nämforsen's reservoir: Nämforsen names Kilforsen as its nearest upstream plant. Levels not checked | inference |
| H336 Ramsele, H737 Edsele | not resolved. The Faxälven document describes only the bypassed natural channels below the dams (9 km and 1.4 km), not where the tailrace water enters | NOT VERIFIED |
| H676 Storfinfors, H395 Korsselbränna | not checked (no appendix found) | NOT VERIFIED |
| H482 Krokströmmen | bad join (`HANDOFF_BLOCKS_1_2.md`) | not applicable |

**Sollefteå is the only free-flowing candidate, and it is still net negative within 1 km.**
- If the 1.05 m of fall is spread to the mouth, the slope is at most 2e-5, transmission from 1 km is 0.986, and
  break-even is 46 km.
- Extreme case, the whole fall inside the 3 km dredged reach: break-even 2.6 km.
- Sea level today is below the RH00 datum here (land uplift), so the real fall may be larger. With 2 m in the first
  3 km, break-even is 1.38 km. With the thalweg factor as well, it is 1.04 km: the only case that comes near 1 km,
  and it needs the steepest assumption on every count.

**Bottom line for the screen:** at 11 of the 17 sites the turbines would sit in water whose level the next reservoir
or lake sets. At Sollefteå the reach is too gentle. On present evidence no screened site has net-positive energy
within 1 km under the 1D model. The four unresolved sites (Ramsele, Edsele, Storfinfors, Korsselbränna) need a map
check: where does the tailrace water enter, and is that reach a reservoir?

## SeaPattern's answer (2026-12-04, 21:12) and what to test

**Statement (verbal, relayed by the team, not a document):** plants one after another, so that a plant discharges
into the next reservoir, is really common at their sites. They do not know the size of the effect on the plant.

So no measurement exists to ask for. Our estimate is new information for them, not a check of something they know.

**Could an on/off test see it?** Script: `verify_detectability.py`, output `verify_detectability.out.txt`.
Conditions: Q 330 m³/s, 5 m deep, 1.3 m/s, C_T 0.9, reservoir-head transmission 0.92 to 0.99.

| Turbine blockage | Rise at plant outlet | Plant loss | Turbine output | On/off pairs needed, window noise 1 / 3 / 10 mm (assumed) |
|---|---|---|---|---|
| 2 % | 1.5 to 1.6 mm | 4 to 5 kW | 2 kW | 7 to 8 / 56 to 65 / 621 to 719 |
| 5 % | 3.7 to 4.0 mm | 11 to 12 kW | 6 kW | 1 to 2 / 9 to 11 / 100 to 115 |
| 10 % | 7.4 to 7.9 mm | 22 to 23 kW | 12 kW | 1 / 3 / 25 to 29 |
| 20 % | 14.8 to 15.9 mm | 43 to 46 kW | 25 kW | 1 / 1 / 7 to 8 |

- The plant's electrical output cannot show this: 11 kW is about 0.01 % of a 100 MW plant.
- The plant's own tailwater gauge can, if its window-averaged noise is a few mm. Expect about ten on/off pairs at
  steady flow for a 5 % array.
- The window noise is an assumption. It must come from the plant's own gauge record: it is the one number to ask
  the plant owner for.
- Side result: at 1.3 m/s, a 5 % array in this section makes only about 6 kW. Reaching the 114 to 342 kW mean
  (1 to 3 GWh/yr) noted in the first table of `VERIFICATION.md` needs much faster water or a far larger swept area.
  At these speeds, both the gain and the plant loss stay small next to the plant. NOT VERIFIED against SeaPattern's
  turbine sizes.
