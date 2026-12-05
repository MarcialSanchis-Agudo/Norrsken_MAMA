"""Which assumptions in the net-energy ratio matter most.

Run from the repository root:   python3 docs/net_energy/verify_net_energy_sensitivity.py
Uses the repository's own backwater solver (hk/backwater.py) for the pool-controlled cases; changes nothing.

Ratio (hk/montecarlo.py, net_energy_ratio; a flag beside the class):
    R = eta (U / u0) (C_T / C_P) T / (1 - Fr^2)
      U/u0 = section mean over local (thalweg) velocity at the turbine, T = fraction of the stage rise reaching
      the outlet. Net energy is positive when R < 1.
Break-even distance in a uniform channel at normal depth (linear, Manning, wide):
    x_be = L ln(R0),  L = 3 h (1 - Fr^2) / (10 S0),  R0 = R with T = 1.

All ranges below are assumptions, chosen to span what the team and Tseng & Musa use; none is a measurement.
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
from hk import backwater as bw  # noqa: E402
from hk import section as sec  # noqa: E402

G = 9.81
rows = []


def report(name, value, tol):
    ok = bool(abs(value) <= tol)
    rows.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {value:.3e} (tol {tol:.0e})")


def info(text):
    print("      " + text)


# ---------------------------------------------------------------- 1. transmission from 1 km: friction vs pool control
def transmission(offset_m, n=0.03, h=5.0, U=1.3, W=100.0, L=1000.0, ds=20.0, reservoir=True):
    s = np.arange(0.0, L + 0.5 * ds, ds)
    S0 = n**2 * U**2 / h ** (4 / 3)
    Q = U * h * W
    zb = (-h + S0 * (0.5 * L - s))[None, :]
    one = np.ones(1)
    hh, tr, crit = bw.solve_profile(Q * one, zb, np.full((1, len(s)), W), np.full((1, len(s)), h), 0 * one, n * one,
                                    ds, (zb[0, -1] + h + offset_m) * one, S0 * one, np.array([reservoir]))
    Uj = Q / sec.area(hh[0, -1], W, h, 0.0)
    return tr[0, -1], hh[0, -1], Uj, S0


t_free, _, _, S0 = transmission(0.0, reservoir=False)
# the solver's transmission is tangent-linear, so it is compared with the linear value 0.8844 in VERIFICATION.md
# (0.8849 there is the finite 1 cm rise from the nonlinear ODE)
report("1  repository solver (tangent-linear), free outfall, n 0.03, from 1 km vs VERIFICATION.md linear 0.8844",
       t_free - 0.8844, 2e-4)
for off in (0.0, 0.5, 1.0, 2.0, 4.0):
    t, hj, Uj, _ = transmission(off)
    Fr2 = Uj**2 / (G * hj)
    Lb = 3 * hj * (1 - Fr2) / (10 * (0.03**2 * Uj**2 / hj ** (4 / 3)))
    info(f"pool {off:.1f} m above normal depth: depth at turbine {hj:.2f} m, U {Uj:.2f} m/s, "
         f"transmitted from 1 km {t:.3f}, local decay length {Lb / 1e3:.0f} km")
for n in (0.025, 0.040):
    t, *_ = transmission(0.0, n=n, reservoir=False)
    info(f"free outfall, n {n}: transmitted from 1 km {t:.3f}")
T_lo = transmission(0.0, n=0.040, reservoir=False)[0]

# ---------------------------------------------------------------- 2. one-at-a-time swings of R at 1 km
# R depends on C_T and C_P only through C_T / C_P, so they are varied as one lever.
# Ideal actuator disc: C_T = 4a(1-a), C_P = 4a(1-a)^2, so C_T / C_P = 1 / (1 - a): 1.5 at the Betz point a = 1/3
# (the Tseng & Musa closure at eps -> 0), falling towards 1 for a lightly loaded (low-power) rotor.
a_ = np.array([0.05, 1 / 3]); info(f"ideal disc C_T/C_P at a = 0.05 and 1/3: {1 / (1 - a_)}")
base = dict(eta=0.9, k=0.8 / 0.35, Uu0=1 / 1.1725, Fr=0.186, T=t_free)
rng_ = dict(  # (low, high), assumptions
    k=(1.5 * 1.05, 0.95 / 0.35),  # Tseng & Musa closure at eps 0.05 (ideal rotor at max power) .. C_T 0.95 / C_P 0.35
    eta=(0.85, 0.95),
    Uu0=(1 / 1.1725, 1.0),        # turbine at the thalweg of a parabola, or at section-mean velocity
    Fr=(0.10, 0.30),
    T=(T_lo, 1.0),                # friction-controlled with n 0.040, or a pool holding the level (T -> 1)
)


def R(p):
    return p["eta"] * p["Uu0"] * p["k"] * p["T"] / (1 - p["Fr"] ** 2)


R0 = R(base)
info(f"baseline R at 1 km = {R0:.3f} (eta 0.9, C_T/C_P 0.8/0.35, thalweg factor 1/1.1725, Fr 0.186, T {t_free:.3f})")
swing = []
for k, (lo, hi) in rng_.items():
    a, b = R(dict(base, **{k: lo})), R(dict(base, **{k: hi}))
    swing.append((abs(np.log(b / a)), k, a, b))
for w, k, a, b in sorted(swing, reverse=True):
    info(f"{k:4s} {rng_[k][0]:.3f}-{rng_[k][1]:.3f}: R {a:.2f} to {b:.2f}  (|ln ratio| {w:.2f})")
best = dict(base, eta=0.85, k=1.575, Uu0=1 / 1.1725, Fr=0.10, T=T_lo)
info(f"all favourable at once (ideal max-power rotor, thalweg, n 0.040, eta 0.85, Fr 0.1): R at 1 km = {R(best):.2f}")
k_be = 1 / R(dict(base, k=1.0))
info(f"with the other baseline values, R < 1 at 1 km needs C_T / C_P < {k_be:.2f}")
report("2  R is linear in C_T/C_P: doubling it doubles R", R(dict(base, k=2 * base["k"])) / R0 - 2, 1e-12)

# ---------------------------------------------------------------- 3. break-even distance: what moves it
h, U = 5.0, 1.3
Fr2 = U**2 / (G * h)
for n in (0.025, 0.030, 0.040):
    S = n**2 * U**2 / h ** (4 / 3)
    L = 3 * h * (1 - Fr2) / (10 * S)
    for lab, ct in (("Tseng & Musa C_T 0.55", 0.55), ("ours C_T 0.80", 0.80)):
        for uu in (1.0, 1 / 1.1725):
            r0 = 0.9 * uu * ct / 0.35 / (1 - Fr2)
            info(f"n {n}: L {L / 1e3:.1f} km | {lab} | U/u0 {uu:.3f}: R0 {r0:.2f}, break-even {L * np.log(r0) / 1e3:.1f} km")
for slope in (5e-4, 1e-3, 2e-3):   # steeper reaches at the same 5 m, 1.3 m/s
    L = 3 * h * (1 - Fr2) / (10 * slope)
    info(f"S0 {slope:.0e} (steeper reach, same h and U): L {L / 1e3:.1f} km, break-even "
         f"{L * np.log(0.9 * 0.55 / 0.35 / (1 - Fr2)) / 1e3:.2f}-{L * np.log(0.9 * 0.8 / 0.35 / (1 - Fr2)) / 1e3:.2f} km")

n_pass = sum(rows)
print(f"\n{n_pass} pass, {len(rows) - n_pass} fail")
