"""Could an on/off test detect the stage rise at the plant?

Run from the repository root:   python3 docs/net_energy/verify_detectability.py

Rise at the turbine row (linear, verified in verify_tseng_musa.py):  dh = C_T B U^2 / (2 g (1 - Fr^2))
Rise at the outlet: dh * T, T = 0.92 to 0.99 for a reservoir-head reach (verify_net_energy_sensitivity.py).
Plant loss: rho g Q eta dh_outlet. Turbine gain: from the loss/gain ratio R.

Detection: on/off pairs of steady-flow windows, each window averaged; difference of means against noise sigma
(standard deviation of one window mean). Pairs needed for a two-sided 5 % test at 80 % power:
    n = 2 (1.96 + 0.84)^2 sigma^2 / dh_outlet^2
The window noise sigma is an ASSUMPTION (1, 3, 10 mm): it depends on the plant's level gauge and operation.
"""
import numpy as np

G, RHO = 9.81, 1000.0
CT, ETA, U, H = 0.9, 0.9, 1.3, 5.0      # C_T ~0.85-1.0 at max power (Gaurier et al. 2020 Table 5); threshold U, h
Fr2 = U**2 / (G * H)
K = 2 * (1.96 + 0.84) ** 2

print("Rise at the outlet, plant loss at Q 330 m3/s (Lasele/Moforsen/Forsmo median flow), and pairs needed")
for B in (0.02, 0.05, 0.10, 0.20):
    dh = CT * B * U**2 / (2 * G * (1 - Fr2))
    for T in (0.92, 0.99):
        d = dh * T
        loss_kw = RHO * G * 330 * ETA * d / 1e3
        n = {s: int(np.ceil(K * (s / 1e3) ** 2 / d**2)) for s in (1, 3, 10)}
        print(f"  blockage {B:4.0%}  T {T:.2f}: rise at outlet {1e3 * d:5.1f} mm, plant loss {loss_kw:6.0f} kW "
              f"(turbine output {loss_kw / (1.89 * T):5.0f} kW at R0 1.89, measured-rotor mean); "
              f"on/off pairs needed at window noise 1/3/10 mm: {n[1]}/{n[3]}/{n[10]}")
