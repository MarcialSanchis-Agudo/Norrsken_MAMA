"""Two inputs we can find without SeaPattern: the reach type below each plant, and a measured C_T / C_P.

Run from the repository root:   python3 docs/net_energy/verify_reach_and_rotor.py

A. Reach type, Ångermanälven main stem.
   Source: Länsstyrelsen Västernorrland, "Bilaga 1 Information om anläggningarna, Ångermanälven och Vojmån"
   (2024-06-14), sections 18, 20, 21, 23, 24, 25, 26. Values extracted from the PDF by a fetch tool and quoted
   with their section; the PDF pages were not viewed by eye.
   Test: tailwater of plant A ~ DG_A - head_A (assumes the headwater at DG). If that lies within the regulation
   amplitude of the next plant's reservoir level DG_B, the reach below A is the head of B's reservoir
   (pool-controlled), and the stage rise from turbines reaches A's outlet almost fully.

B. Rotor C_T / C_P measured.
   Source: Gaurier et al. (2020), J. Mar. Sci. Eng. 8, 463, Table 5 (read on screen): mean power and thrust on a
   D = 0.724 m horizontal-axis tidal rotor at the TSR of maximum power (TSR ~ 4), current only,
   nominal speeds 0.8 m/s (case 1) and 1.0 m/s (case 4), three facilities. Thrust measured on the rotor.
   C_T / C_P = T U / P (the rotor area and rho cancel).
"""
import numpy as np

G = 9.81
rows = []


def report(name, value, tol):
    ok = bool(abs(value) <= tol)
    rows.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {value:.3e} (tol {tol:.0e})")


def info(t):
    print("      " + t)


# ---------------------------------------------------------------- A. reach type
# name, repo id, head_m, DG_m, amplitude_m (DG - SG, or the stated allowed drop), section, next plant downstream
plants = [
    # upper main stem (sections 12, 14, 15, 16, 17)
    ("Stenkullafors", "H766", 24.0, 326.5, 0.30, "12.4", "Åsele"),
    ("Åsele", None, 11.0, 303.0, 0.35, "14.4 (DG up to 303.75 at times)", "Hällby"),
    ("Hällby", "H617", 29.0, 292.00, 0.80, "15.5", "Gulsele"),
    ("Gulsele", "H697", 28.7, 263.20, 1.25, "16.4 (tailrace outlet 4.4 km below dam, 16.1)", "Degerforsen"),
    ("Degerforsen", None, 24.0, 234.50, 1.25, "17.4", "Edensforsen"),
    # lower main stem (sections 18, 20, 21, 23, 24, 25, 26)
    ("Edensforsen", "H757", 28.0, 210.50, 210.50 - 209.25, "18.4", "Långbjörn"),
    ("Långbjörn", "H533", 34.0, 182.00, 1.00, "20.4, 20.5.1", "Lasele"),
    ("Lasele", "H361", 54.0, 148.2, 1.50, "21.4, 21.5.1", "Nämforsen"),
    ("Nämforsen", None, 22.0, 94.00, 94.00 - 93.00, "23.4, 23.5.1", "Moforsen"),
    ("Moforsen", "H385", 28.1, 71.50, 71.50 - 70.50, "24.4", "Forsmo"),
    ("Forsmo", "H326", 33.0, 43.40, 1.60, "25.4, 25.5.1", "Sollefteå"),
    ("Sollefteå", "H716", 9.2, 10.25, 10.25 - 9.0, "26.4 (RH00)", None),
    # Stalon: intake from Kultsjön (DG at pegel Saxnäs, 7.4), head 199 m (8.4), outlet to Malgomaj (DG 9.1)
    ("Stalon", "H402", 199.0, 542.21, 5.00, "7.4, 8.4", "Malgomaj"),
    ("Malgomaj", None, 0.0, 343.5, 6.5, "9.1 (lake)", None),
]
dg = {p[0]: p[3] for p in plants}
amp = {p[0]: p[4] for p in plants}
ROUND = 0.5   # heads are printed to the metre or so; allow half a metre of rounding
print("A. Tailwater of each plant (DG - head) against the next reservoir's DG")
pool = []
for name, rid, head, DG, a, sec, nxt in plants:
    tw = DG - head
    if nxt:
        gap = tw - dg[nxt]
        ok = abs(gap) <= amp[nxt] + ROUND
        verdict = "head of next reservoir" if ok else "NOT a pool: fall left between plants"
        pool.append(ok)
        info(f"{name:13s} ({rid or 'not in screen'}): tailwater ~{tw:7.2f} m; {nxt} DG {dg[nxt]:7.2f} m; "
             f"gap {gap:+.2f} m; next amplitude {amp[nxt]:.2f} m -> {verdict}  [{sec}]")
    elif name == "Sollefteå":
        info(f"{name:13s} ({rid}): tailwater ~{tw:.2f} m RH00; no plant downstream; the river falls about "
             f"{tw:.1f} m to sea level (datum, distance NOT VERIFIED)")
report("A  every checked plant (Stenkullafors to Forsmo, and Stalon) discharges into the next reservoir or lake", float(not all(pool)), 0)

# ---------------------------------------------------------------- B. measured rotor ratio
table5 = {  # facility: (P case 1 [W], P case 4 [W], T case 1 [N], T case 4 [N])
    "IFREMER": (44.5, 89.2, 112.9, 188.7),
    "CNR-INM": (43.8, 86.9, 111.0, 174.5),
    "FLOWAVE": (52.9, 104.0, 132.5, 206.1),
}
print("\nB. C_T / C_P = T U / P at maximum power (TSR ~ 4), nominal U")
ks = []
rho, D = 1000.0, 0.724
A = np.pi * D**2 / 4
for fac, (p1, p4, t1, t4) in table5.items():
    for U, P, T in ((0.8, p1, t1), (1.0, p4, t4)):
        k = T * U / P
        ks.append(k)
        info(f"{fac:8s} U {U:.1f}: C_P {P / (0.5 * rho * A * U**3):.3f}, C_T {T / (0.5 * rho * A * U**2):.3f}, "
             f"C_T/C_P {k:.2f}")
ks = np.array(ks)
info(f"range {ks.min():.2f} to {ks.max():.2f}, mean {ks.mean():.2f}. Speeds were at least 2 cm/s above nominal "
     f"(paper, Table 4 text), so each ratio is low by about 2 to 3 %")
report("B  C_P, C_T from Table 5 are consistent: C_T/C_P = T U / P identity", (ks[0] - 112.9 * 0.8 / 44.5), 1e-12)

# ---------------------------------------------------------------- C. what this does to the answer
print("\nC. Loss/gain with the measured ratio")
h, U = 5.0, 1.3
Fr2 = U**2 / (G * h)
for label, k in (("measured min", ks.min()), ("measured mean", ks.mean()), ("measured max", ks.max()),
                 ("Tseng & Musa ideal", 1.5 * 1.05), ("ours (0.8/0.35)", 0.8 / 0.35)):
    R0 = 0.9 * k / (1 - Fr2)
    line = f"{label:18s} C_T/C_P {k:.2f}: at outlet R0 {R0:.2f};"
    for n in (0.025, 0.035):
        S = n**2 * U**2 / h ** (4 / 3)
        L = 3 * h * (1 - Fr2) / (10 * S)
        line += f" n {n}: break-even {L * np.log(R0) / 1e3:.1f} km;"
    for T in (0.92, 0.97, 0.99):
        line += f" pool T {T}: R {R0 * T:.2f};"
    info(line)
report("C  measured ratio sits between Tseng & Musa ideal and ours",
       float(not (1.5 * 1.05 < ks.mean() < 0.8 / 0.35)), 0)


# ---------------------------------------------------------------- D. Sollefteå: bounds on the reach to the sea
print("\nD. Sollefteå (H716): about 1.05 m of fall to sea level (DG 10.25 - head 9.2, RH00)")
lat1, lon1 = 63.1679, 17.2771          # site.json (JRC point, not the verified outlet)
lat2, lon2 = 62.80, 17.9333            # Ångermanälven mouth, 62°48'N 17°56'E (Wikipedia infobox)
R_E = 6371.0
p1, p2 = np.radians(lat1), np.radians(lat2)
dlat, dlon = p2 - p1, np.radians(lon2 - lon1)
d_km = 2 * R_E * np.arcsin(np.sqrt(np.sin(dlat / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dlon / 2) ** 2))
fall = 10.25 - 9.2
h, U = 5.0, 1.3
Fr2 = U**2 / (G * h)
k = ks.mean()
R0 = 0.9 * k / (1 - Fr2)
info(f"straight-line distance to the mouth {d_km:.1f} km (river length is longer)")
for lab, S in (("fall spread to the mouth (upper bound on slope)", fall / (d_km * 1e3)),
               ("whole fall in the 3 km dredged reach (extreme)", fall / 3000.0)):
    L = 3 * h * (1 - Fr2) / (10 * S)
    info(f"{lab}: S {S:.1e}, L {L / 1e3:.1f} km, transmitted from 1 km {np.exp(-1000 / L):.3f}, "
         f"break-even {L * np.log(R0) / 1e3:.1f} km (C_T/C_P {k:.2f})")
# sea level today sits below the RH00 datum here (land uplift), so the real fall may be larger: try 2 m
for f2, uu in ((2.0, 1.0), (2.0, 1 / 1.1725)):
    S = f2 / 3000.0
    L = 3 * h * (1 - Fr2) / (10 * S)
    info(f"2 m fall in the first 3 km, thalweg factor {uu:.3f}: L {L / 1e3:.2f} km, "
         f"break-even {L * np.log(R0 * uu) / 1e3:.2f} km")
report("D  even with the whole fall in the first 3 km, break-even at Sollefteå lies beyond 1 km",
       float(3 * h * (1 - Fr2) / (10 * fall / 3000.0) * np.log(R0) <= 1000), 0)

n_pass = sum(rows)
print(f"\n{n_pass} pass, {len(rows) - n_pass} fail")
