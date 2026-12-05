"""Net-energy check against Tseng & Musa (2025), Garrett & Cummins (2007) and Houlsby et al. (2008).

Run from the repository root or from docs/net_energy:   python3 docs/net_energy/verify_tseng_musa.py
Needs numpy, scipy, sympy.

Source status (see NET_ENERGY_CHECK.md):
  Tseng & Musa, Renewable Energy 238 (2025) 121916: full text read (open copy, EGU26-13125 supplement).
      Equation numbers below are theirs.
  Garrett & Cummins, JFM 588 (2007) 243: abstract only (paywalled). Only the abstract's end points are used.
  Houlsby, Draper & Oldfield (2008): report not opened this session. The cubic is the one already used in
      verify_external.py, as reprinted in Hunt et al. (arXiv 2408.16705, eq. 14).

Sections
  A  Tseng & Musa eq. 10 is the momentum balance eq. 4 with the drag of eq. 9 (sympy).
  B  Eq. 10 reproduces their Table 1 "modeled" rises.
  C  Eq. 10 and the Houlsby cubic are the same momentum balance (one fixes the downstream depth, the other the
     upstream depth): exact agreement when C_T B = (3/2) c_p eps (1 + eps).
  D  Eq. 7 (power over dissipation = 2 / (3 (1 + eps))) against the Garrett & Cummins abstract end points.
  E  Linearised: Tseng & Musa's stage rise and loss/gain are our formulas with C_T / C_P = (3/2)(1 + eps).
  F  Ratio at the dam: their quoted 0.78 (c_p 0.45, eta 0.85) and 2/3 (eta = 1).
  G  Break-even and 5 %-recovery distances from their eqs. 11, 12, 15 against their Figs. 6, 7 and text.
  H  Wanapum and Priest Rapids (their Table 2) against their quoted recovery distances.
  I  SeaPattern threshold conditions: break-even distance under both thrust closures, Chezy and Manning.
"""
import numpy as np
import sympy as sp
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

G = 9.81
rows = []


def report(name, value, tol, unit=""):
    ok = bool(abs(value) <= tol)
    rows.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {value:.3e}{unit} (tol {tol:.0e})")


def info(text):
    print("      " + text)


# ---------------------------------------------------------------- A. eq. 10 from eq. 4 and eq. 9
y, F2, cp, eps, q, g, h0 = sp.symbols("y Fr2 c_p epsilon q g h_0", positive=True)
h1 = y * h0
V1 = q / h1
# eq. 4 with h2 = h0, F_D / (gamma W) from eq. 9: (3/4) c_p eps (1+eps) h1 V1^2 / g  (A_ch1 = W h1)
lhs = q**2 / (g * h1) + h1**2 / 2
rhs = q**2 / (g * h0) + h0**2 / 2 + sp.Rational(3, 4) * cp * eps * (1 + eps) * h1 * V1**2 / g
mom = sp.expand((lhs - rhs) * 2 * y / h0**2)
mom = sp.simplify(mom.subs(q**2, F2 * g * h0**3))
eq10 = y**3 - 2 * (F2 + sp.Rational(1, 2)) * y + (2 - sp.Rational(3, 2) * cp * eps * (1 + eps)) * F2
report("A  eq. 10 printed = eq. 4 + eq. 9 rearranged (sympy residual)", float(sp.simplify(mom - eq10) != 0), 0)


def tm_rise(Fr2, K):
    """h1/h0 - 1 from eq. 10 with K = (3/2) c_p eps (1+eps) (or C_T eps for a general thrust)."""
    f = lambda yy: yy**3 - 2 * (Fr2 + 0.5) * yy + (2 - K) * Fr2
    return brentq(f, 1.0, 1.5, xtol=1e-16, rtol=1e-15) - 1.0


def K_tm(c_p, e):
    return 1.5 * c_p * e * (1 + e)


# ---------------------------------------------------------------- B. Table 1
table1 = [  # name, Fr, eps, c_p, modeled dh/h0 in % as printed
    ("Hill et al.", 0.27, 0.072, 0.40, 0.18),
    ("Chamorro et al.", 0.12, 0.062, 0.45, 0.03),
    ("Gunawan et al.", 0.40, 0.16, 0.25, 0.66),
    ("Kartezhnikova & Ravens", 0.263, 0.1725, 0.32, 0.36),
]
worst = 0.0
for name, Fr, e, c, pr in table1:
    x = 100 * tm_rise(Fr**2, K_tm(c, e))
    worst = max(worst, abs(x - pr))
    info(f"Table 1 {name}: eq. 10 gives {x:.3f} %, paper {pr:.2f} %")
report("B  eq. 10 reproduces Table 1 modeled dh/h0 (max abs diff, percentage points; table rounds to 0.01)", worst, 0.006)

# ---------------------------------------------------------------- C. Houlsby cubic (as reprinted) is the same balance
def houlsby_drop(Fr2u, CTB):
    # x^3/2 - 3x^2/2 + (1 - Fr^2 + C_T B Fr^2/2) x - C_T B Fr^2/2 = 0, x = (h_up - h_down)/h_up, upstream Fr
    return brentq(lambda x: 0.5 * x**3 - 1.5 * x**2 + (1 - Fr2u + 0.5 * CTB * Fr2u) * x - 0.5 * CTB * Fr2u, 0.0, 0.5, xtol=1e-16, rtol=1e-15)


rng = np.random.default_rng(1)
worst = 0.0
for _ in range(2000):
    Fr0, e, c = rng.uniform(0.05, 0.45), rng.uniform(0.01, 0.2), rng.uniform(0.2, 0.5)
    r = tm_rise(Fr0**2, K_tm(c, e))
    Fr2u = Fr0**2 / (1 + r) ** 3                      # Froude number on the raised upstream side
    xh = houlsby_drop(Fr2u, K_tm(c, e))             # thrust coefficient B C_T on upstream depth and velocity
    worst = max(worst, abs(xh - r / (1 + r)) / (r / (1 + r)))
report("C  Tseng & Musa eq. 10 vs Houlsby cubic (Hunt eq. 14), same physical state (relative)", worst, 1e-9)

# ---------------------------------------------------------------- D. eq. 7 vs Garrett & Cummins abstract
# Abstract: fractional power loss rises from 1/3 to 2/3 as the spanned fraction goes from 0 to near 1,
# i.e. useful fraction 2/3 -> 1/3. Eq. 7: P_CEC / P_diss = 2 / (3 (1 + eps)).
eq7 = lambda e: 2 / (3 * (1 + e))
report("D  eq. 7 at eps = 0 vs G&C abstract (useful 2/3)", eq7(0.0) - 2 / 3, 1e-15)
report("D  eq. 7 at eps = 1 vs G&C abstract (useful 1/3)", eq7(1.0) - 1 / 3, 1e-15)
info("between the end points eq. 7 is NOT VERIFIED against Garrett & Cummins (full text not read)")

# ---------------------------------------------------------------- E. linearisation = our formula
x_, K_, Fs = sp.symbols("x K Fr2", positive=True)
cub = (1 + x_) ** 3 - 2 * (Fs + sp.Rational(1, 2)) * (1 + x_) + (2 - K_) * Fs
x_lin = sp.solve(sp.series(cub, x_, 0, 2).removeO(), x_)[0]
report("E  linearised eq. 10: dh/h0 = K Fr^2 / (2 (1 - Fr^2))", float(sp.simplify(x_lin - K_ * Fs / (2 * (1 - Fs))) != 0), 0)
# ours: dh = C_T B U^2 / (2 g (1 - Fr^2)) -> dh/h0 = C_T B Fr^2 / (2 (1 - Fr^2)), so K = C_T B and B = eps:
CT_tm = sp.Rational(3, 2) * cp * (1 + eps)
# eq. 15 linearised: gain/loss = c_p eps Fr^2 / (2 eta x); ours loss/gain = eta C_T / (C_P (1 - Fr^2))
eta = sp.symbols("eta", positive=True)
gain_over_loss_tm = cp * eps * Fs / (2 * eta * (K_ * Fs / (2 * (1 - Fs))))
ours = eta * CT_tm / (cp * (1 - Fs))
report("E  linearised eq. 15 = 1 / [eta C_T / (C_P (1 - Fr^2))] with C_T = (3/2) c_p (1 + eps)",
       float(sp.simplify(gain_over_loss_tm.subs(K_, CT_tm * eps) * ours - 1) != 0), 0)
for e in (0.0, 0.05, 0.2):
    info(f"Tseng & Musa implied C_T / C_P = {1.5 * (1 + e):.3f} at eps = {e}; ours 0.8 / 0.35 = {0.8 / 0.35:.3f}; "
         f"Betz (8/9)/(16/27) = {(8 / 9) / (16 / 27):.3f}")


# ---------------------------------------------------------------- F. ratio at the dam
def gain_over_loss_at(Fr2, c_p, e, et, frac=1.0, K=None):
    K = K_tm(c_p, e) if K is None else K
    r = tm_rise(Fr2, K)
    return 0.5 * c_p * e * Fr2 / et / (r * frac) / (1 + r) ** 2   # eq. 15, rise at dam = frac * rise at CEC


grid = [gain_over_loss_at(F**2, 0.45, e, 0.85) for F in np.linspace(0.05, 0.4, 36) for e in np.linspace(0.01, 0.2, 39)]
info(f"Fig. 5a range (c_p 0.45, eta 0.85, Fr 0.05-0.4, eps 0.01-0.2): gain/loss {min(grid):.3f} to {max(grid):.3f}")
report("F  max gain/loss at the dam vs text 'approximately 0.78'", max(grid) - 0.78, 0.01)
lim = gain_over_loss_at(1e-4, 0.45, 1e-4, 1.0)
report("F  eta = 1, small Fr and eps -> 2/3 (text)", lim - 2 / 3, 1e-3)
lim2 = gain_over_loss_at(0.01**2, 0.45, 0.005, 1.0)
info(f"Fig. 5b point (Fr 0.01, eps 0.5 %, eta 1): {lim2:.4f}")


# ---------------------------------------------------------------- G. distances: eqs. 11, 12, 15
def rise_profile(Fr0, S, dh0, h0=1.0, friction="chezy", smax=2e4):
    """Integrate eq. 11 upstream from the CEC (s = distance upstream, in units of h0). Returns dense solution."""
    q = Fr0 * np.sqrt(G * h0**3)
    if friction == "chezy":
        Cf = S / Fr0**2
        Sf = lambda h: Cf * q**2 / (G * h**3)
    else:  # Manning, wide channel: Sf = S (h0/h)^(10/3)
        Sf = lambda h: S * (h0 / h) ** (10 / 3)
    f = lambda s, h: [-(S - Sf(h[0])) / (1 - q**2 / (G * h[0] ** 3))]
    return solve_ivp(f, [0, smax * h0], [h0 + dh0], dense_output=True, rtol=1e-11, atol=1e-14)


def distances(Fr0, S, c_p, e, et, K=None, friction="chezy", h0=1.0):
    K = K_tm(c_p, e) if K is None else K
    r = tm_rise(Fr0**2, K)
    sol = rise_profile(Fr0, S, r * h0, h0, friction)
    frac = lambda s: (sol.sol(s)[0] - h0) / (r * h0)
    gol = lambda s: gain_over_loss_at(Fr0**2, c_p, e, et, frac(s), K)
    s_be = 0.0 if gol(0) >= 1 else brentq(lambda s: gol(s) - 1, 0, sol.t[-1])
    s_5 = brentq(lambda s: frac(s) - 0.05, 0, sol.t[-1])
    return s_be / h0, s_5 / h0, r


be = {}
for e in (0.05, 0.10, 0.15, 0.20):
    be[e], s5, r = distances(0.3, 0.0005, 0.45, e, 0.85)
    info(f"Fig. 6 (Fr 0.3, S 0.0005, c_p 0.45, eta 0.85) eps {e:.2f}: break-even dL/h0 = {be[e]:.0f}, "
         f"5 % recovery {s5:.0f}; linear L ln R = {(1 - .09) / (3 * .0005) * np.log(0.85 * 1.5 * (1 + e) / (1 - .09)):.0f}")
report("G  Fig. 6b break-even within the plotted 100-500 window and ordered by eps (read from figure ~230-330)",
       float(not (100 < be[0.05] < be[0.10] < be[0.15] < be[0.20] < 500)), 0)
for Fr, S, txt in ((0.2, 0.0002, 4800), (0.3, 0.00045, 2000), (0.4, 0.0008, 1000)):
    b, s5, _ = distances(Fr, S, 0.45, 0.15, 0.85)
    info(f"Fig. 7 Fr {Fr}, S {S}: 5 % recovery dL/h0 = {s5:.0f} (text ~{txt}); break-even {b:.0f}")
    report(f"G  Fig. 7 Fr {Fr}: 5 % recovery vs text (relative)", s5 / txt - 1, 0.1)

# ---------------------------------------------------------------- H. case studies, Table 2
for name, h0_, Fr, S, txt_rel, txt_km in (("Wanapum", 9.58, 0.16, 0.00013, 3000, 28.74),
                                           ("Priest Rapids", 5.81, 0.46, 0.0011, 300, 1.74)):
    b, s5, _ = distances(Fr, S, 0.45, 0.05, 0.85)
    info(f"{name}: our integration of eqs. 11-12 gives 5 % recovery at dL/h0 = {s5:.0f} ({s5 * h0_ / 1e3:.1f} km), "
         f"break-even {b:.0f} ({b * h0_ / 1e3:.2f} km); paper text: 'zero loss' at ~{txt_rel} ({txt_km} km); "
         f"ratio ours/paper {s5 / txt_rel:.2f}")
    sol = rise_profile(Fr, S, 0.001 * h0_, h0_)
    left = (sol.sol(txt_rel * h0_)[0] - h0_) / (0.001 * h0_)
    info(f"{name}: under eqs. 11-12, {100 * left:.0f} % of the rise still remains at the paper's quoted 'zero loss' distance")
    rows.append(None)  # discrepancy recorded, not a pass/fail check

# ---------------------------------------------------------------- I. SeaPattern threshold conditions
print()
info("SeaPattern threshold: h 5 m, U 1.3 m/s (Fr 0.186), uniform wide channel at normal depth, blockage 5 %")
h0_, U = 5.0, 1.3
Fr = U / np.sqrt(G * h0_)
for n in (0.025, 0.030, 0.035):
    S = n**2 * U**2 / h0_ ** (4 / 3)
    for lab, K, cpv, et in (("Tseng & Musa closure, c_p 0.35, eta 0.9", None, 0.35, 0.9),
                            ("ours, C_T 0.8, C_P 0.35, eta 0.9", 0.8 * 0.05, 0.35, 0.9)):
        for fr in ("chezy", "manning"):
            b, s5, r = distances(Fr, S, cpv, 0.05, et, K=K, friction=fr, h0=h0_)
            sol = rise_profile(Fr, S, r * h0_, h0_, fr)
            t1 = (sol.sol(1000.0)[0] - h0_) / (r * h0_)
            info(f"n {n}: S {S:.2e} | {lab:40s} | {fr:7s}: rise {1000 * r * h0_:.1f} mm, at dam ratio loss/gain "
                 f"{1 / gain_over_loss_at(Fr**2, cpv, 0.05, et, 1.0, K):.2f}, transmitted from 1 km {t1:.3f}, "
                 f"break-even {b * h0_ / 1e3:.1f} km")

# consistency with the repository's figures (VERIFICATION.md: 0.885 at 1 km for n 0.03, Manning)
S = 0.03**2 * U**2 / h0_ ** (4 / 3)
sol = rise_profile(Fr, S, 0.01, h0_, "manning")
report("I  Manning integration reproduces VERIFICATION.md 0.8849 at 1 km (n 0.03, 1 cm rise)",
       (sol.sol(1000.0)[0] - h0_) / 0.01 - 0.8849, 2e-4)

n_pass = sum(1 for r in rows if r is True)
n_fail = sum(1 for r in rows if r is False)
print(f"\n{n_pass} pass, {n_fail} fail")
