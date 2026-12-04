"""Checks of the twin against published models and an open-source solver.
Run: python3 verify_external.py        (needs: pip install pyswmm)

A. Backwater profile against EPA SWMM 5 (dynamic wave, run to steady state).
B. Turbine stage rise against the open-channel actuator-disc cubic of Houlsby, Draper & Oldfield (2008).
C. Lateral velocity against the Shiono & Knight method (lateral mixing, no secondary-flow term).
"""
import os
import tempfile

import numpy as np
from scipy.optimize import brentq

from hk import backwater as bw
from hk import section as sec

G = sec.G
rows = []


def report(name, value, tol, unit=""):
    ok = bool(value <= tol)
    rows.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {value:.3e}{unit} (tol {tol:.0e})")
    assert ok, name


def info(text):
    print("      " + text)


# ---------------------------------------------------------------- A. SWMM
def std_step(Q, zb, area, perim, n, ds, h_end):
    """Reference standard step with the usual single-channel conveyance K = A (A/P)^(2/3) / n."""
    E = lambda h: h + Q ** 2 / (2 * G * area(h) ** 2)
    Sf = lambda h: (Q * n / (area(h) * (area(h) / perim(h)) ** (2 / 3))) ** 2
    h = np.empty(len(zb)); h[-1] = h_end
    for i in range(len(zb) - 2, -1, -1):
        f = lambda x: zb[i] + E(x) - zb[i + 1] - E(h[i + 1]) - 0.5 * (Sf(x) + Sf(h[i + 1])) * ds
        h[i] = brentq(f, 0.6 * h[i + 1], h[i + 1] + 5)
    return h


def run_swmm(Q, zb, n, ds, stage_end, shape, geom1, geom2, hours=24):
    from pyswmm import Nodes, Simulation
    ns = len(zb)
    L = ["[OPTIONS]", "FLOW_UNITS CMS", "FLOW_ROUTING DYNWAVE", "LINK_OFFSETS DEPTH", "START_DATE 01/01/2026",
         "START_TIME 00:00:00", "END_DATE 01/02/2026", f"END_TIME {hours % 24:02d}:00:00" if hours < 24 else "END_TIME 00:00:00",
         "REPORT_STEP 01:00:00", "ROUTING_STEP 1", "VARIABLE_STEP 0", "INERTIAL_DAMPING NONE", "NORMAL_FLOW_LIMITED FROUDE",
         "ALLOW_PONDING NO", "MAX_TRIALS 20", "HEAD_TOLERANCE 0.0001", "", "[JUNCTIONS]"]
    for i in range(ns - 1):
        L.append(f"J{i} {zb[i]:.6f} 30 {(stage_end - zb[i]) if stage_end is not None else 6.0:.4f} 0 0")
    L += ["", "[OUTFALLS]", f"OUT {zb[-1]:.6f} FIXED {stage_end:.6f} NO" if stage_end is not None else f"OUT {zb[-1]:.6f} NORMAL NO", "", "[CONDUITS]"]
    for i in range(ns - 1):
        to = f"J{i + 1}" if i + 1 < ns - 1 else "OUT"
        L.append(f"C{i} J{i} {to} {ds} {n} 0 0 {Q} 0")
    L += ["", "[XSECTIONS]"]
    for i in range(ns - 1):
        L.append(f"C{i} {shape} {geom1} {geom2} 0 0 1")
    L += ["", "[INFLOWS]", f'J0 FLOW "" FLOW 1.0 1.0 {Q}', "", "[REPORT]", "INPUT NO", "CONTROLS NO", "SUBCATCHMENTS NONE", "NODES NONE", "LINKS NONE", ""]
    d = tempfile.mkdtemp()
    inp = os.path.join(d, "reach.inp")
    with open(inp, "w") as f:
        f.write("\n".join(L))
    with Simulation(inp) as sim:
        nodes = Nodes(sim)
        for _ in sim:
            pass
        depth = np.array([nodes[f"J{i}"].depth for i in range(ns - 1)] + [nodes["OUT"].depth])
        inflow_out = nodes["OUT"].total_inflow
    return depth, inflow_out


try:
    import pyswmm
    del pyswmm
    HAVE_SWMM = True
except Exception:
    HAVE_SWMM = False

ds = 20.0
s = np.arange(0, 1000 + ds / 2, ds)
Q, n, S0 = 900.0, 0.03, 1.9e-4
zb = -6.0 + S0 * (500 - s)
one = np.ones(1)
if HAVE_SWMM:
    # A1. rectangular channel, 100 m wide, pool 1 m above the reference level (an M1 backwater curve)
    W = 100.0; stage = 1.0
    h_swmm, q_out = run_swmm(Q, zb, n, ds, stage, "RECT_OPEN", 30, W)
    h_ref = std_step(Q, zb, lambda h: W * h, lambda h: W + 2 * h, n, ds, stage - zb[-1])
    h_twin, _, _ = bw.solve_profile(Q * one, zb[None, :], np.full((1, len(s)), W), np.full((1, len(s)), 6.0), 0 * one, n * one, ds,
                                    stage * one, S0 * one, np.ones(1, bool))
    info(f"rectangular: SWMM outflow {q_out:.2f} of {Q:.0f} m3/s; depth at outlet: SWMM {h_swmm[0]:.4f}, reference step {h_ref[0]:.4f}, twin {h_twin[0, 0]:.4f} m")
    report("A1 SWMM is steady (outflow equals inflow, relative)", abs(q_out / Q - 1), 1e-4)
    report("A1 rectangular: standard step with full wetted perimeter vs SWMM (max depth difference)", np.max(np.abs(h_ref - h_swmm)), 5e-3, " m")
    d1 = np.max(np.abs(h_twin[0] - h_swmm))
    report("A1 rectangular: twin (wide-channel perimeter) vs SWMM (max depth difference)", d1, 5e-2, " m")
    u_bias = np.max(np.abs((Q / (W * h_twin[0])) / (Q / (W * h_swmm)) - 1))
    info(f"wide-channel assumption: twin depth lower by up to {100 * np.max(1 - h_twin[0] / h_swmm):.2f} %, velocity higher by up to {100 * u_bias:.2f} %")

    # A2. prismatic parabola (r = 0.5), 160 m wide at 7 m depth, same pool
    Wp, hp = 160.0, 7.0; zb2 = -7.0 + S0 * (500 - s); yfull = 30.0
    T = lambda h: Wp * np.sqrt(h / hp)
    A = lambda h: T(h) * h / 1.5
    def P(h):
        x = 4 * h / T(h)
        return T(h) / 2 * (np.sqrt(1 + x * x) + np.log(x + np.sqrt(1 + x * x)) / x)
    h_swmm2, q2 = run_swmm(Q, zb2, n, ds, stage, "PARABOLIC", yfull, float(T(yfull)))
    h_ref2 = std_step(Q, zb2, A, P, n, ds, stage - zb2[-1])
    h_twin2, _, _ = bw.solve_profile(Q * one, zb2[None, :], np.full((1, len(s)), Wp), np.full((1, len(s)), hp), 0.5 * one, n * one, ds,
                                     stage * one, S0 * one, np.ones(1, bool))
    info(f"parabola: depth at outlet: SWMM {h_swmm2[0]:.4f}, reference step {h_ref2[0]:.4f}, twin {h_twin2[0, 0]:.4f} m")
    report("A2 SWMM is steady (relative)", abs(q2 / Q - 1), 1e-4)
    report("A2 parabola: standard step with single-channel conveyance vs SWMM (max depth difference)", np.max(np.abs(h_ref2 - h_swmm2)), 5e-3, " m")
    d2 = np.max(np.abs(h_twin2[0] - h_swmm2))
    report("A2 parabola: twin (per-vertical conveyance) vs SWMM (max depth difference)", d2, 5e-2, " m")
    K_ratio = sec.shape_integral(0.5) / ((2 / 3) ** (5 / 3))
    info(f"per-vertical conveyance is {100 * (K_ratio - 1):.1f} % larger than single-channel for a wide parabola; "
         f"twin depth differs from SWMM by up to {100 * np.max(np.abs(h_twin2[0] / h_swmm2 - 1)):.2f} %")

    # A3, A4. the same two channels with a free outfall (uniform flow), where friction sets the depth
    h3, q3 = run_swmm(Q, zb, n, ds, None, "RECT_OPEN", 30, W)
    t3, _, _ = bw.solve_profile(Q * one, zb[None, :], np.full((1, len(s)), W), np.full((1, len(s)), 6.0), 0 * one, n * one, ds,
                                0 * one, S0 * one, np.zeros(1, bool))
    hn_full = brentq(lambda h: Q * n / (W * h * (W * h / (W + 2 * h)) ** (2 / 3)) - np.sqrt(S0), 1, 20)
    report("A3 rectangular, free outfall: SWMM mid-reach depth vs Manning normal depth with full perimeter", abs(h3[25] - hn_full), 5e-3, " m")
    info(f"rectangular, free outfall: depth SWMM {h3[25]:.3f} m, twin {t3[0, 25]:.3f} m; mean velocity SWMM {Q / (W * h3[25]):.3f}, twin {Q / (W * t3[0, 25]):.3f} m/s "
         f"(twin {100 * (h3[25] / t3[0, 25] - 1):+.1f} % faster)")
    h4, q4 = run_swmm(Q, zb2, n, ds, None, "PARABOLIC", yfull, float(T(yfull)))
    t4, _, _ = bw.solve_profile(Q * one, zb2[None, :], np.full((1, len(s)), Wp), np.full((1, len(s)), hp), 0.5 * one, n * one, ds,
                                0 * one, S0 * one, np.zeros(1, bool))
    hn_single = brentq(lambda h: Q * n / (A(h) * (A(h) / P(h)) ** (2 / 3)) - np.sqrt(S0), 1, 20)
    report("A4 parabola, free outfall: SWMM mid-reach depth vs single-channel Manning normal depth", abs(h4[25] - hn_single), 5e-3, " m")
    info(f"parabola, free outfall: depth SWMM {h4[25]:.3f} m, twin {t4[0, 25]:.3f} m; mean velocity SWMM {Q / A(h4[25]):.3f}, twin {Q / A(t4[0, 25]):.3f} m/s "
         f"(twin {100 * (A(h4[25]) / A(t4[0, 25]) - 1):+.1f} % faster)")
else:
    print("SKIP  A: pyswmm not installed")

# ---------------------------------------------------------------- B. actuator disc in open channel flow
# Houlsby, Draper & Oldfield (2008), as written in Hunt et al. (arXiv 2408.16705, eq. 14), x = dh / h:
#   x^3/2 - 3 x^2/2 + (1 - Fr^2 + C_T B Fr^2 / 2) x - C_T B Fr^2 / 2 = 0
def cubic_drop(Fr2, CTB):
    return brentq(lambda x: 0.5 * x ** 3 - 1.5 * x ** 2 + (1 - Fr2 + 0.5 * CTB * Fr2) * x - 0.5 * CTB * Fr2, 0.0, 0.5)

rng = np.random.default_rng(5)
worst = worst_lin = 0.0
for _ in range(2000):
    h, U, B, CT = rng.uniform(4, 12), rng.uniform(0.8, 2.5), rng.uniform(0.005, 0.10), rng.uniform(0.5, 0.95)
    Fr2 = U * U / (G * h)
    # the cubic is a momentum balance between far upstream and far downstream: check it as such
    x = cubic_drop(Fr2, CT * B)
    hd = h * (1 - x)
    resid = 0.5 * G * (h * h - hd * hd) - 0.5 * CT * B * h * U * U - U * h * (U * h / hd - U)
    worst = max(worst, abs(resid) / (0.5 * G * h * h))
    twin = CT * B * U * U / (2 * G * (1 - Fr2))          # the twin's stage rise, with A_t / A = B
    worst_lin = max(worst_lin, abs(twin / (x * h) - 1))
report("B  published cubic is the upstream-to-downstream momentum balance (relative residual)", worst, 1e-12)
report("B  twin stage rise C_T B U^2 / (2 g (1 - Fr^2)) vs the cubic, blockage up to 10 % (relative)", worst_lin, 2e-2)
x5 = cubic_drop(1.5 ** 2 / (G * 6), 0.8 * 0.05) * 6
info(f"example: 6 m deep, 1.5 m/s, blockage 5 %, C_T 0.8: cubic {1000 * x5:.2f} mm, twin {1000 * 0.8 * 0.05 * 1.5 ** 2 / (2 * G * (1 - 1.5 ** 2 / (G * 6))):.2f} mm")

# ---------------------------------------------------------------- C. Shiono & Knight lateral distribution
# rho g S H - rho (f/8) sqrt(1 + (dH/dy)^2) U^2 + d/dy[ rho lam H^2 sqrt(f/8) U dU/dy ] = Gamma,  Gamma = 0 here.
# With w = U^2 the equation is linear in w.  f from Manning: f = 8 g n^2 / H^(1/3).
def skm(y, H, S, n, lam, slope_factor=True):
    N = len(y); dy = y[1] - y[0]
    f8 = G * n * n / np.maximum(H, 1e-9) ** (1 / 3)
    beta = np.sqrt(1 + np.gradient(H, dy) ** 2) if slope_factor else np.ones(N)
    D = 0.5 * lam * H ** 2 * np.sqrt(f8)                   # d/dy[ D dw/dy ]
    Dm = 0.5 * (D[1:] + D[:-1])
    A = np.zeros((N, N)); b = G * S * H
    for i in range(1, N - 1):
        A[i, i - 1] = -Dm[i - 1] / dy ** 2; A[i, i + 1] = -Dm[i] / dy ** 2
        A[i, i] = f8[i] * beta[i] + (Dm[i - 1] + Dm[i]) / dy ** 2
    A[0, 0] = A[-1, -1] = 1.0; b = b.copy(); b[0] = b[-1] = 0.0
    return np.sqrt(np.maximum(np.linalg.solve(A, b), 0.0))

# C0. the numerical scheme against the analytic Shiono-Knight solution for constant depth, walls at +-b
Hc, bw_, Sc, lam = 5.0, 40.0, 2e-4, 0.07
yc = np.linspace(-bw_, bw_, 1601)
f8c = G * 0.03 ** 2 / Hc ** (1 / 3)
gam = np.sqrt(2 / lam) * f8c ** 0.25 / Hc
exact = np.sqrt(G * Sc * Hc / f8c * (1 - np.cosh(gam * yc) / np.cosh(gam * bw_)))
report("C0 SKM scheme vs analytic constant-depth solution (max velocity difference)", np.max(np.abs(skm(yc, np.full_like(yc, Hc), Sc, 0.03, lam) - exact)), 2e-3, " m/s")

# C1. f-n link: with no mixing, SKM returns the twin's profile
hmax, Wt, r, nn, Ssk = 7.0, 160.0, 0.5, 0.03, 2e-4
y = np.linspace(-Wt / 2, Wt / 2, 2001)
H = sec.local_depth(y, hmax, Wt, hmax, r)
u0 = np.sqrt(Ssk) * H ** (2 / 3) / nn
report("C1 SKM with zero mixing and no bed-slope factor equals the twin's profile (max difference)",
       np.max(np.abs(skm(y, H, Ssk, nn, 1e-12, slope_factor=False) - u0)), 1e-6, " m/s")
info(f"the twin leaves out SKM's bed-slope factor sqrt(1 + (dH/dy)^2): largest effect {1000 * np.max(np.abs(skm(y, H, Ssk, nn, 1e-12) - u0)):.1f} mm/s, "
     f"at the deepest line {1e6 * abs(skm(y, H, Ssk, nn, 1e-12)[1000] - u0[1000]):.1f} micrometres/s")

# C2. effect of mixing at equal discharge, for the pool-site section and for narrower ones
def peak_ratio(Wt, hmax, r, lam):
    y = np.linspace(-Wt / 2, Wt / 2, 2001)
    H = sec.local_depth(y, hmax, Wt, hmax, r)
    u_no = np.sqrt(Ssk) * H ** (2 / 3) / nn
    u_mix = skm(y, H, Ssk, nn, lam)
    q_no, q_mix = np.trapezoid(u_no * H, y), np.trapezoid(u_mix * H, y)
    return (u_mix.max() * q_no / q_mix) / u_no.max()        # same Q: velocity scales with sqrt(S)
print("      thalweg velocity with mixing / without, at equal discharge:")
for lam_ in (0.07, 0.24, 0.5):
    vals = [peak_ratio(Wt_, 7.0, 0.5, lam_) for Wt_ in (160.0, 80.0, 40.0)]
    print(f"        lambda {lam_:4.2f}: width 160 m {vals[0]:.4f}, 80 m {vals[1]:.4f}, 40 m {vals[2]:.4f}")
report("C2 mixing lowers the fastest point by under 1 % for the 160 m parabola at lambda = 0.07", 1 - peak_ratio(160.0, 7.0, 0.5, 0.07), 1e-2)

print(f"\n{sum(rows)} of {len(rows)} checks passed")
