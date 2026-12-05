"""Checks for Block 3 (hydraulic twin). Run: python3 verify_block3.py
Every check prints a residual and asserts a tolerance. Results are logged in VERIFICATION.md.
"""
import numpy as np
from scipy.integrate import quad, solve_ivp

from hk import backwater as bw
from hk import montecarlo as mc
from hk import section as sec

G = sec.G
rng = np.random.default_rng(1)
rows = []


def report(name, resid, tol):
    ok = bool(resid <= tol)
    rows.append((name, resid, tol, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}: residual {resid:.3e} (tol {tol:.0e})")
    assert ok, name


# 1. section closed forms against quadrature -------------------------------------------------
worst_A = worst_Q = worst_I = worst_M = 0.0
for r in (0.0, 0.2, 0.5, 0.7, 1.0):
    for _ in range(5):
        W, href, h, Q = rng.uniform(40, 300), rng.uniform(2, 9), rng.uniform(1, 12), rng.uniform(50, 2000)
        T = float(sec.top_width(h, W, href, r))
        pts = None if r == 0 else [0.0]
        A_num = quad(lambda y: float(sec.local_depth(y, h, W, href, r)), -T / 2, T / 2, limit=200)[0]
        Q_num = quad(lambda y: float(sec.local_velocity(y, Q, h, W, href, r) * sec.local_depth(y, h, W, href, r)),
                     -T / 2, T / 2, limit=200)[0]
        worst_A = max(worst_A, abs(A_num / sec.area(h, W, href, r) - 1))
        worst_Q = max(worst_Q, abs(Q_num / Q - 1))
        # momentum function M = Q^2/(g A) + int h(y)^2/2 dy ;  dM/dh = A (1 - Fr^2)
        def M(hh):
            TT = float(sec.top_width(hh, W, href, r))
            first = quad(lambda y: float(sec.local_depth(y, hh, W, href, r)) ** 2 / 2, -TT / 2, TT / 2, limit=200)[0]
            return Q ** 2 / (G * sec.area(hh, W, href, r)) + first
        e = 1e-4 * h
        dM = (M(h + e) - M(h - e)) / (2 * e)
        ref = sec.area(h, W, href, r) * (1 - sec.froude2(Q, h, W, href, r))
        worst_M = max(worst_M, abs(dM - ref) / abs(sec.area(h, W, href, r)))
    if r > 0:
        I_num = quad(lambda x: (1 - x ** (1 / r)) ** (5 / 3), 0, 1)[0]
        worst_I = max(worst_I, abs(I_num / sec.shape_integral(r) - 1))
report("area A = T h/(1+r) vs quadrature of local depth", worst_A, 1e-7)
report("lateral velocity profile integrates back to Q", worst_Q, 1e-7)
report("shape integral I(r) (Gamma form) vs quadrature", worst_I, 1e-7)
report("momentum function: dM/dh = A (1 - Fr^2) (relative to A)", worst_M, 1e-5)

ratio_parab = (1 / 1.5) / sec.shape_integral(0.5)
print(f"      parabola: thalweg velocity / section mean = {ratio_parab:.4f} (earlier log: 1.17)")
report("parabola thalweg/mean velocity vs earlier verified 1.17", abs(ratio_parab - 1.17), 5e-3)

# 2. critical and normal depth, derivatives --------------------------------------------------
N = 2000
r = rng.uniform(0, 1, N); W = rng.uniform(40, 300, N); href = rng.uniform(2, 9, N)
Q = rng.uniform(50, 2000, N); n = rng.uniform(0.02, 0.05, N); S0 = 10 ** rng.uniform(-4.5, -2.5, N)
hc = sec.critical_depth(Q, W, href, r); hn = sec.normal_depth(Q, W, href, r, n, S0)
report("critical depth gives Fr^2 = 1", np.max(np.abs(sec.froude2(Q, hc, W, href, r) - 1)), 1e-10)
report("normal depth gives Sf = S0 (relative)", np.max(np.abs(sec.friction_slope(Q, hn, W, href, r, n) / S0 - 1)), 1e-10)
h = rng.uniform(1.5, 12, N) * 1.0; e = 1e-5
dE = (sec.specific_energy(Q, h + e, W, href, r) - sec.specific_energy(Q, h - e, W, href, r)) / (2 * e)
report("dE/dh = 1 - Fr^2", np.max(np.abs(dE - (1 - sec.froude2(Q, h, W, href, r)))), 1e-6)
dSf = (sec.friction_slope(Q, h + e, W, href, r, n) - sec.friction_slope(Q, h - e, W, href, r, n)) / (2 * e)
ref = -2 * (5 / 3 + r) * sec.friction_slope(Q, h, W, href, r, n) / h
report("dSf/dh = -2 (5/3 + r) Sf / h (relative)", np.max(np.abs(dSf / ref - 1)), 1e-6)

# 3. uniform channel returns normal depth -----------------------------------------------------
ds = 20.0; s = np.arange(0, 1000 + ds / 2, ds); ns = len(s)
def prismatic(N, Wv, d_mean, S0v):
    zb = -d_mean[:, None] + S0v[:, None] * (500 - s)[None, :]
    return zb, np.repeat(Wv[:, None], ns, 1), np.maximum(-zb, 0.2)
N = 200
r = rng.uniform(0, 1, N); W = rng.uniform(60, 300, N); n = rng.uniform(0.025, 0.04, N)
S0 = 10 ** rng.uniform(-4.2, -3.2, N); Q = rng.uniform(200, 1500, N); dm = rng.uniform(4, 9, N)
zb, WW, hr = prismatic(N, W, dm, S0)
# free control: for r > 0 the section is not prismatic in href, so test uniformity with r = 0
r0 = np.zeros(N)
hfree, _, _ = bw.solve_profile(Q, zb, WW, hr, r0, n, ds, np.zeros(N), S0, np.zeros(N, bool))
hn = sec.normal_depth(Q, W, 1.0, r0, n, S0)
report("uniform rectangular channel, free outfall: depth = normal depth (m)", np.max(np.abs(hfree - hn[:, None])), 1e-8)
hres, _, _ = bw.solve_profile(Q, zb, WW, hr, r0, n, ds, zb[:, -1] + hn, S0, np.ones(N, bool))
report("uniform rectangular channel, pool at normal depth: depth = normal depth (m)", np.max(np.abs(hres - hn[:, None])), 1e-8)

# 4. stage-rise decay against the earlier verified value --------------------------------------
nn = 0.03; h0 = 5.0; U0 = 1.3; q = U0 * h0; S0c = nn ** 2 * U0 ** 2 / h0 ** (4 / 3); Wc = 100.0
one = np.ones(1)
zb, WW, hr = prismatic(1, Wc * one, 5.0 * one, S0c * one)
args = (q * Wc * one, zb, WW, hr, 0 * one, nn * one, ds)
hb, tr, _ = bw.solve_profile(*args, zb[:, -1] + h0, S0c * one, np.ones(1, bool))
hp, _, _ = bw.solve_profile(*args, zb[:, -1] + h0 + 0.01, S0c * one, np.ones(1, bool))
frac_fd = float((hp[0, 0] - hb[0, 0]) / 0.01)
def rhs(x, hv):
    return [(S0c - nn ** 2 * q ** 2 / hv[0] ** (10 / 3)) / (1 - q ** 2 / (G * hv[0] ** 3))]
sol = solve_ivp(rhs, [0, -1000], [h0 + 0.01], rtol=1e-11, atol=1e-13)
frac_ode = (sol.y[0, -1] - h0) / 0.01
print(f"      fraction of a 1 cm rise reaching the outlet from 1 km: step {frac_fd:.5f}, ODE {frac_ode:.5f}, tangent {tr[0, -1]:.5f}")
report("stage-rise decay: standard step vs ODE (earlier log 0.885)", abs(frac_fd - frac_ode), 2e-4)
report("stage-rise decay: tangent-linear vs finite difference", abs(tr[0, -1] - frac_fd), 5e-4)
report("stage-rise decay vs earlier logged 0.8849", abs(frac_ode - 0.8849), 1e-3)

# 5. non-prismatic reach: standard step vs an independent ODE integration ----------------------
worst_h = worst_t = 0.0
for trial in range(6):
    rr = rng.uniform(0.0, 0.8); nv = rng.uniform(0.025, 0.04); S0v = 10 ** rng.uniform(-4, -3.3)
    dmv = rng.uniform(5, 8); Qv = rng.uniform(300, 1200)
    amp = rng.uniform(0.1, 0.3); W0 = rng.uniform(120, 250)
    wfun = lambda x: W0 * (1 + amp * np.sin(2 * np.pi * x / 700.0))
    zfun = lambda x: -dmv + S0v * (500 - x)
    pool = rng.uniform(-0.3, 0.6)
    # standard step on a 5 m grid; ODE: dh/ds = (S0 - Sf + Q^2/(g A^3) dA/ds|h) / (1 - Fr^2)
    s5 = np.arange(0, 1000 + 2.5, 5.0)
    zb5 = zfun(s5)[None, :]; W5 = wfun(s5)[None, :]; hr5 = np.maximum(-zb5, 0.2)
    hb5, tr5, cr5 = bw.solve_profile(Qv * one, zb5, W5, hr5, rr * one, nv * one, 5.0, pool * one, S0v * one, np.ones(1, bool))
    def rhs2(x, hv):
        hh = hv[0]; e = 1e-3
        A = lambda xx: sec.area(hh, wfun(xx), max(-zfun(xx), 0.2), rr)
        dAds = (A(x + e) - A(x - e)) / (2 * e)
        Wx, hx = wfun(x), max(-zfun(x), 0.2)
        Sf = sec.friction_slope(Qv, hh, Wx, hx, rr, nv)
        return [(S0v - Sf + Qv ** 2 / (G * A(x) ** 3) * dAds) / (1 - sec.froude2(Qv, hh, Wx, hx, rr))]
    sol = solve_ivp(rhs2, [1000, 0], [pool - zfun(1000.0)], rtol=1e-10, atol=1e-12)
    worst_h = max(worst_h, abs(sol.y[0, -1] - hb5[0, 0]))
    hp5, _, _ = bw.solve_profile(Qv * one, zb5, W5, hr5, rr * one, nv * one, 5.0, pool * one + 1e-4, S0v * one, np.ones(1, bool))
    worst_t = max(worst_t, abs((hp5[0, 0] - hb5[0, 0]) / 1e-4 - tr5[0, -1]))
    assert not cr5.any()
report("non-prismatic reach: outlet depth, standard step (5 m) vs ODE (m)", worst_h, 2e-4)
report("non-prismatic reach: tangent-linear transmission vs finite difference", worst_t, 1e-5)

# 6. velocity rises with discharge (so 'exceeded 50 % of the time' = value at Q50) --------------
N = 400
x = mc.draw_inputs({
    "d_mean_m": {"dist": "uniform", "low": 4, "high": 9}, "bed_slope": {"dist": "lognormal", "median": 3e-4, "gsd": 1.8},
    "n_manning": {"dist": "uniform", "low": 0.025, "high": 0.04}, "shape_r": {"dist": "uniform", "low": 0, "high": 0.8},
    "w_scale": {"dist": "fixed", "value": 1.0}, "Q50_m3s": {"dist": "uniform", "low": 200, "high": 1200},
    "q95_ratio": {"dist": "fixed", "value": 1.0}, "pool_offset_m": {"dist": "uniform", "low": -0.5, "high": 0.5},
    "pool_drop_low_m": {"dist": "fixed", "value": 0.0}, "reservoir_control": {"dist": "bernoulli", "p": 0.5}}, N, 3)
reach_s = [0, 250, 500, 750, 1000]; reach_w = [150, 120, 180, 140, 160]
sg = np.arange(0, 1001, 20.0); w0 = np.interp(sg, reach_s, reach_w)
def thalweg_u(Qmult):
    Qv = x["Q50_m3s"] * Qmult
    zb = -x["d_mean_m"][:, None] + x["bed_slope"][:, None] * (500 - sg)[None, :]
    WW = np.repeat(w0[None, :], N, 0); hr = np.maximum(-zb, 0.2)
    hh, _, _ = bw.solve_profile(Qv, zb, WW, hr, x["shape_r"], x["n_manning"], 20.0, x["pool_offset_m"],
                                x["bed_slope"], x["reservoir_control"] > 0.5)
    return sec.local_velocity(0.0, Qv[:, None], hh, WW, hr, x["shape_r"][:, None])
u1, u2 = thalweg_u(1.0), thalweg_u(1.1)
report("thalweg velocity does not fall when Q rises 10 % (min du, m/s; 400 draws x 51 stations)", max(0.0, -(u2 - u1).min()), 0.0)

# 7. Monte Carlo against the closed form for the synthetic rectangular site -------------------
pri = {"d_mean_m": {"dist": "fixed", "value": 6.0}, "bed_slope": {"dist": "lognormal", "median": 1.9e-4, "gsd": 1.3},
       "n_manning": {"dist": "uniform", "low": 0.025, "high": 0.035}, "shape_r": {"dist": "fixed", "value": 0.0},
       "w_scale": {"dist": "normal", "mean": 1.0, "sd": 0.05, "low": 0.8, "high": 1.2},
       "Q50_m3s": {"dist": "lognormal", "median": 900.0, "gsd": 1.1}, "q95_ratio": {"dist": "uniform", "low": 0.65, "high": 0.9},
       "pool_offset_m": {"dist": "fixed", "value": 0.0}, "pool_drop_low_m": {"dist": "fixed", "value": 0.0},
       "reservoir_control": {"dist": "fixed", "value": 0.0}}
xin, out = mc.run(pri, [0, 1000], [100, 100], n_draws=20000, seed=7)
Wd = 100 * xin["w_scale"]
hn50 = sec.normal_depth(xin["Q50_m3s"], Wd, 1.0, 0.0, xin["n_manning"], xin["bed_slope"])
hn95 = sec.normal_depth(xin["Q50_m3s"] * xin["q95_ratio"], Wd, 1.0, 0.0, xin["n_manning"], xin["bed_slope"])
U50 = xin["Q50_m3s"] / (Wd * hn50)
exact = (hn95 >= 5.0) & (U50 > 1.3)
mism = int(np.sum(exact != out["suitable"]))
print(f"      p_suitable: Monte Carlo {out['suitable'].mean():.4f}, closed form {exact.mean():.4f}, draws that differ {mism} of 20000")
report("synthetic rectangular site: per-draw class vs closed form (mismatching draws)", mism, 0)
fr2 = U50 ** 2 / (G * hn50)
ratio_formula = 0.9 * (0.8 / 0.35) / (1 - fr2) * out["stage_rise_frac"]
m = out["suitable"]
report("net-energy ratio = eta C_T/(C_P (1-Fr^2)) x transmitted fraction (rectangular)",
       np.nanmax(np.abs(out["net_energy_ratio"][m] / ratio_formula[m] - 1)), 1e-8)
Sfn = xin["bed_slope"]; Lbw = 3 * hn50 * (1 - fr2) / (10 * Sfn)
report("transmitted fraction vs linearised exp(-x/L), x = 1000 m (uniform flow)",
       np.nanmax(np.abs(out["stage_rise_frac"][m] - np.exp(-1000 / Lbw[m]))), 2e-3)

# 8. deterministic known answers ---------------------------------------------------------------
def fixed(Q50, ratio):
    p = {k: ({"dist": "fixed", "value": v}) for k, v in dict(d_mean_m=6.0, bed_slope=0.03 ** 2 * 1.5 ** 2 / 6 ** (4 / 3),
         n_manning=0.03, shape_r=0.0, w_scale=1.0, Q50_m3s=Q50, q95_ratio=ratio, pool_offset_m=0.0,
         pool_drop_low_m=0.0, reservoir_control=0.0).items()}
    return mc.run(p, [0, 1000], [100, 100], n_draws=50, seed=0)[1]
a = fixed(900.0, 700.0 / 900.0)   # h = 6.00 m, U = 1.50 m/s at Q50; h = 5.16 m at Q95 -> suitable
b = fixed(900.0, 600.0 / 900.0)   # h = 4.70 m at Q95 -> depth fails
c = fixed(560.0, 0.99)            # U = 1.24 m/s at Q50 -> velocity fails
print(f"      known answers: suitable {a['suitable'].mean():.0f}, shallow {b['suitable'].mean():.0f} (depth_ok {b['depth_ok'].mean():.0f}, velocity_ok {b['velocity_ok'].mean():.0f}), slow {c['suitable'].mean():.0f} (velocity_ok {c['velocity_ok'].mean():.0f})")
report("known-answer sites classified as designed",
       abs(a["suitable"].mean() - 1) + b["suitable"].mean() + b["depth_ok"].mean() + abs(b["velocity_ok"].mean() - 1)
       + c["suitable"].mean() + c["velocity_ok"].mean(), 0)

# 9. the class rests on the three brief criteria; the net-energy hypothesis cannot change it -------
xin2, base = mc.run(pri, [0, 1000], [100, 100], n_draws=20000, seed=7)
_, harsh = mc.run(pri, [0, 1000], [100, 100], n_draws=20000, seed=7, config={"C_T": 3.0, "C_P": 0.1})
_, kind = mc.run(pri, [0, 1000], [100, 100], n_draws=20000, seed=7, config={"C_T": 0.05, "C_P": 0.59})
same = int(np.sum(base["suitable"] != base["zone_ok"]) + np.sum(harsh["suitable"] != base["suitable"]) + np.sum(kind["suitable"] != base["suitable"]))
flag = int(np.sum(base["net_energy_ok"] != (base["zone_ok"] & (base["net_energy_ratio"] < 1))))
print(f"      net_energy_ok share: default {base['net_energy_ok'].mean():.3f}, harsh turbine {harsh['net_energy_ok'].mean():.3f}, mild turbine {kind['net_energy_ok'].mean():.3f}; suitable share {base['suitable'].mean():.4f} in all three")
report("class label = zone_ok and does not change with turbine coefficients (draws that differ)", same, 0)
report("net_energy_ok = zone_ok and loss/gain < 1 (draws that differ)", flag, 0)

# 10. scenario options ---------------------------------------------------------------------------
pfix = dict(pri, n_manning={"dist": "fixed", "value": 0.03})
_, a1 = mc.run(pfix, [0, 1000], [100, 100], n_draws=5000, seed=3, config={"n_factor": 1.12})
_, a2 = mc.run(dict(pri, n_manning={"dist": "fixed", "value": 0.03 * 1.12}), [0, 1000], [100, 100], n_draws=5000, seed=3)
_, a3 = mc.run(pri, [0, 1000], [100, 100], n_draws=5000, seed=3, config={"exclude_first_m": 0.0})
_, a4 = mc.run(pri, [0, 1000], [100, 100], n_draws=5000, seed=3)
_, a5 = mc.run(pri, [0, 1000], [100, 100], n_draws=5000, seed=3, config={"exclude_first_m": 2000.0})
bad = int(np.sum(a1["suitable"] != a2["suitable"]) + np.sum(a3["suitable"] != a4["suitable"]) + a5["suitable"].sum()
          + np.sum(np.abs(a1["depth_low_max_m"] - a2["depth_low_max_m"]) > 1e-12))
report("scenario options: n_factor equals scaling n; exclude 0 m changes nothing; exclude 2 km leaves no zone", bad, 0)

# 11. Bayesian update from a measurement: reweighting, posterior sampling and the closed form agree ----
obs = [{"input": "n_manning", "value": 0.031, "sd": 0.0015}, {"input": "bed_slope", "value": 2.2e-4, "sd": 0.2e-4}]
xp, op = mc.run(pri, [0, 1000], [100, 100], n_draws=60000, seed=5)
w = mc.likelihood_weights(xp, obs); ess = mc.effective_sample_size(w)
p_rw = float((w * op["suitable"]).sum() / w.sum())
_, oq = mc.run(pri, [0, 1000], [100, 100], n_draws=20000, seed=6, obs=obs)
p_ps = float(oq["suitable"].mean())
xc = mc.draw_inputs(pri, 400000, 8, obs)
Wc = 100 * xc["w_scale"]
h50 = sec.normal_depth(xc["Q50_m3s"], Wc, 1.0, 0.0, xc["n_manning"], xc["bed_slope"])
h95 = sec.normal_depth(xc["Q50_m3s"] * xc["q95_ratio"], Wc, 1.0, 0.0, xc["n_manning"], xc["bed_slope"])
p_cf = float(((h95 >= 5.0) & (xc["Q50_m3s"] / (Wc * h50) > 1.3)).mean())
z_rw = abs(p_rw - p_cf) / np.sqrt(p_cf * (1 - p_cf) / ess)
z_ps = abs(p_ps - p_cf) / np.sqrt(p_cf * (1 - p_cf) / 20000)
print(f"      after measuring n and slope: closed form {p_cf:.4f}, reweighting {p_rw:.4f} ({ess:.0f} effective draws), posterior sampling {p_ps:.4f}; prior was {op['suitable'].mean():.4f}")
report("Bayesian update: reweighting and posterior sampling vs closed form (largest deviation, standard errors)", max(z_rw, z_ps), 4.0)
report("posterior draws of a measured input have the analytic mean for a flat prior (relative)",
       abs(np.mean(xc["n_manning"]) / 0.031 - 1), 5e-3)

# 12. steep reaches with a critical section: every output stays finite ------------------------------
steep = dict(pri, bed_slope={"dist": "lognormal", "median": 3e-3, "gsd": 3.0}, d_mean_m={"dist": "lognormal", "median": 5.0, "gsd": 2.0},
             shape_r={"dist": "uniform", "low": 0.2, "high": 0.7})
_, st = mc.run(steep, [0, 1000], [60, 60], n_draws=20000, seed=9)
z = st["zone_ok"]
bad = int(np.sum(~np.isfinite(st["net_energy_ratio"][z])) + np.sum(~np.isfinite(st["stage_rise_frac"][z])) + np.sum(st["net_energy_ratio"][z] < 0))
print(f"      steep case: {st['critical_control'].mean():.2f} of draws have a critical section, {z.mean():.3f} have a zone, {np.mean(st['stage_rise_frac'][z] == 0):.3f} of those are cut off from the outlet by it")
report("steep reaches: loss-to-gain ratio is finite and non-negative wherever a zone exists (draws that fail)", bad, 0)

# 13. measurements that the update used to ignore ----------------------------------------------------
# (a) a measurement of an input whose prior is a single value replaces it
fx = dict(pri, d_mean_m={"dist": "fixed", "value": 6.0})
xf = mc.draw_inputs(fx, 200000, 11, [{"input": "d_mean_m", "value": 9.0, "sd": 0.2}])
report("measured input with a fixed prior: posterior mean and sd are the measurement's (largest relative deviation)",
       max(abs(xf["d_mean_m"].mean() / 9.0 - 1), abs(xf["d_mean_m"].std() / 0.2 - 1)), 1e-2)
# (b) q95_ratio measured while the priors give Q95_m3s: joint resampling against importance weighting
pq = {k: v for k, v in pri.items() if k != "q95_ratio"}
pq["Q50_m3s"] = {"dist": "lognormal", "median": 300.0, "gsd": 1.3}
pq["Q95_m3s"] = {"dist": "lognormal", "median": 150.0, "gsd": 2.3}
oq95 = [{"input": "q95_ratio", "value": 0.30, "sd": 0.03}]
x0 = mc.draw_inputs(pq, 2_000_000, 12)
w0 = mc.likelihood_weights(x0, oq95)
x1 = mc.draw_inputs(pq, 200000, 13, oq95)
ref = [float((w0 * x0[k]).sum() / w0.sum()) for k in ("q95_ratio", "Q50_m3s")]
got = [float(x1[k].mean()) for k in ("q95_ratio", "Q50_m3s")]
print(f"      q95_ratio measured 0.30 +/- 0.03: posterior mean ratio {got[0]:.4f} (weighted prior {ref[0]:.4f}, prior {x0['q95_ratio'].mean():.4f}); Q50 {got[1]:.1f} ({ref[1]:.1f})")
report("q95_ratio measured, priors give Q95_m3s: joint posterior sampling vs importance weighting (largest relative deviation)",
       max(abs(g / r - 1) for g, r in zip(got, ref)), 1e-2)
# (c) without measurements the draws are unchanged by the new code path
xa, xb = mc.draw_inputs(pq, 5000, 3), mc.draw_inputs(pq, 5000, 3, [])
report("no measurement: draws identical with obs=None and obs=[] (largest absolute difference)",
       max(float(np.max(np.abs(xa[k] - xb[k]))) for k in xa), 0.0)

print(f"\n{sum(r[3] for r in rows)} of {len(rows)} checks passed")
