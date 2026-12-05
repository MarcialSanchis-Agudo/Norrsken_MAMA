"""Data for the four net-energy figures (EasyPlotter block, Hydraulic_norsken).

Run from the repository root:   python3 docs/net_energy/easyplotter/make_figures.py
Writes docs/net_energy/easyplotter/data/*.csv and figures.json (what each figure plots).
Every value comes from relations already checked in docs/net_energy/verify_*.py; see the "source" fields.
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, ROOT)
from hk import backwater as bw  # noqa: E402
from hk import section as sec  # noqa: E402

G = 9.81
DATA = os.path.join(HERE, "data")
os.makedirs(DATA, exist_ok=True)
H, U = 5.0, 1.3
FR2 = U**2 / (G * H)


def write_csv(name, header, rows):
    path = os.path.join(DATA, name)
    with open(path, "w") as f:
        f.write(",".join(header) + "\n")
        for r in rows:
            f.write(",".join(f"{v:.6g}" if isinstance(v, float) else str(v) for v in r) + "\n")
    return f"docs/net_energy/easyplotter/data/{name}"


figs = []

# F1 loss/gain against distance, uniform reach, n 0.030 (Manning, linearised decay; verify_tseng_musa.py E, I)
n = 0.030
S = n**2 * U**2 / H ** (4 / 3)
L = 3 * H * (1 - FR2) / (10 * S)
x = np.linspace(0, 10, 101)
ks = {"ideal_rotor_1.58": 1.5 * 1.05, "measured_rotor_2.03": 2.03, "team_assumption_2.29": 0.8 / 0.35}
rows = [[float(xi)] + [float(0.9 * k / (1 - FR2) * np.exp(-xi * 1e3 / L)) for k in ks.values()] for xi in x]
p = write_csv("f1_loss_over_gain.csv", ["distance_km"] + list(ks), rows)
figs.append(dict(
    id="hn-f1-loss-over-gain", file=p, kind="line",
    title="Plant loss over turbine gain, by distance from the outlet",
    x="distance_km", xlabel="Distance of the turbine row below the outlet (km)", xscale="linear",
    ylabel="Plant loss / turbine gain", yscale="linear", refline=1.0,
    series=[("ideal_rotor_1.58", "Ideal rotor (Tseng & Musa), C_T/C_P 1.58"),
            ("measured_rotor_2.03", "Measured rotor (Gaurier 2020), 2.03"),
            ("team_assumption_2.29", "Team assumption, 0.8/0.35")],
    note=f"Uniform reach at SeaPattern thresholds (5 m, 1.3 m/s), n 0.030, decay length {L / 1e3:.1f} km; "
         "net positive below the line",
    source="verify_tseng_musa.py (E, I), verify_reach_and_rotor.py (B)"))

# F2 transmission from 1 km and velocity at the turbine, against pool height (repository solver)
def transmission(offset, n=0.03, W=100.0, Lr=1000.0, ds=20.0):
    s = np.arange(0.0, Lr + 0.5 * ds, ds)
    S0 = n**2 * U**2 / H ** (4 / 3)
    Q = U * H * W
    zb = (-H + S0 * (0.5 * Lr - s))[None, :]
    one = np.ones(1)
    hh, tr, _ = bw.solve_profile(Q * one, zb, np.full((1, len(s)), W), np.full((1, len(s)), H), 0 * one,
                                 n * one, ds, (zb[0, -1] + H + offset) * one, S0 * one, np.array([True]))
    return float(tr[0, -1]), float(Q / sec.area(hh[0, -1], W, H, 0.0))


rows = []
for off in np.linspace(0, 4, 17):
    t, u = transmission(float(off))
    rows.append([float(off), t, u])
p = write_csv("f2_pool_control.csv", ["pool_above_normal_m", "transmitted_from_1km", "velocity_ms"], rows)
figs.append(dict(
    id="hn-f2-pool-control", file=p, kind="line",
    title="A reservoir downstream: more of the rise reaches the plant, and the water slows",
    x="pool_above_normal_m", xlabel="Downstream pool above normal depth (m)", xscale="linear",
    ylabel="Share of a rise 1 km downstream that reaches the outlet", yscale="linear",
    series=[("transmitted_from_1km", "Share reaching the outlet"), ("velocity_ms", "Velocity at the turbine (m/s)")],
    y2=["velocity_ms"], y2label="Velocity at the turbine (m/s)",
    note="Rectangular 100 m channel, normal depth 5 m at 1.3 m/s, n 0.030, repository solver hk/backwater.py",
    source="verify_net_energy_sensitivity.py (1)"))

# F3 tailwater minus next reservoir level, per plant (Länsstyrelsen Bilaga 1)
plants = [("Stenkullafors", 302.5, 303.0, 0.35), ("Hällby", 263.0, 263.2, 1.25), ("Gulsele", 234.5, 234.5, 1.25),
          ("Edensforsen", 182.5, 182.0, 1.0), ("Långbjörn", 148.0, 148.2, 1.5), ("Lasele", 94.2, 94.0, 1.0),
          ("Moforsen", 43.4, 43.4, 1.6), ("Forsmo", 10.4, 10.25, 1.25), ("Stalon", 343.21, 343.5, 6.5)]
rows = [[name, round(tw - nxt, 2), amp] for name, tw, nxt, amp in plants]
p = write_csv("f3_staircase.csv", ["plant", "tailwater_minus_next_level_m", "next_reservoir_amplitude_m"], rows)
figs.append(dict(
    id="hn-f3-staircase", file=p, kind="bar",
    title="Each plant's tailwater sits at the next reservoir's level",
    x="plant", xlabel="Plant (screened sites)", xscale="categorical",
    ylabel="Metres", yscale="linear",
    series=[("tailwater_minus_next_level_m", "Tailwater minus next reservoir's maximum level"),
            ("next_reservoir_amplitude_m", "Next reservoir's regulation range")],
    note="Tailwater = own maximum regulated level minus head; Länsstyrelsen Västernorrland, Bilaga 1 (2024)",
    source="verify_reach_and_rotor.py (A)"))

# F4 on/off pairs needed to see the rise on the tailwater gauge
K = 2 * (1.96 + 0.84) ** 2
B = np.array([0.02, 0.03, 0.05, 0.075, 0.10, 0.15, 0.20])
rows = []
for b in B:
    d = 0.9 * b * U**2 / (2 * G * (1 - FR2)) * 0.95
    rows.append([float(100 * b), 1e3 * d] + [float(max(1, np.ceil(K * (s / 1e3) ** 2 / d**2))) for s in (1, 3, 10)])
p = write_csv("f4_detectability.csv", ["blockage_pct", "rise_at_outlet_mm", "noise_1mm", "noise_3mm", "noise_10mm"],
              rows)
figs.append(dict(
    id="hn-f4-detectability", file=p, kind="line",
    title="On/off pairs needed to see the rise on the plant's tailwater gauge",
    x="blockage_pct", xlabel="Turbine blockage of the cross-section (%)", xscale="linear",
    ylabel="On/off pairs (5 % test, 80 % power)", yscale="log",
    series=[("noise_1mm", "Gauge noise 1 mm"), ("noise_3mm", "3 mm"), ("noise_10mm", "10 mm")],
    note="C_T 0.9, transmission 0.95; gauge noise per averaging window is assumed",
    source="verify_detectability.py"))

with open(os.path.join(HERE, "figures.json"), "w") as f:
    json.dump(figs, f, indent=1, ensure_ascii=False)
for fg in figs:
    print(fg["id"], "->", fg["file"])
