"""Independent certification of Block 3 physics (hk/section.py, hk/backwater.py, hk/montecarlo.py).

Run from the repository root:   python3 docs/certification/certify_physics.py
Nothing here reuses hk formulas to check hk: every reference value is computed from first principles with its
own code (numerical quadrature, an ODE integrator, a brute-force lateral search), then compared with hk.

P1 section closed forms (area, conveyance, critical and normal depth, depth and velocity bands) vs quadrature
P2 backwater: hk standard step vs an independent gradually-varied-flow ODE on non-prismatic reaches
P3 transmission: hk tangent-linear vs finite difference of the independent ODE
P4 criteria per draw: hk.evaluate vs an independent brute-force evaluation on a fine lateral grid
P5 Bayesian update: likelihood weighting and posterior sampling vs the conjugate normal result
P6 former defects D1 (measurement against a point prior) and D2 (q95_ratio obs with a Q95_m3s prior): now checks
P7 clamped transmission: how often hk sets a negative step ratio to 0, on the real site H716
"""
import json
import os
import sys

import numpy as np
from scipy.integrate import quad, solve_ivp
from scipy.optimize import brentq

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from hk import backwater as bw  # noqa: E402  (code under test)
from hk import montecarlo as mc  # noqa: E402
from hk import section as sec  # noqa: E402

G = 9.81
rows = []


def report(tag, name, value, tol, note=""):
    ok = bool(value <= tol)
    rows.append((tag, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {tag} {name}: {value:.3e} (tol {tol:.0e}){'  ' + note if note else ''}")


def finding(tag, text):
    rows.append((tag, None))
    print(f"NOTE  {tag} {text}")


# ---------------------------------------------------------------- independent section model
def depth_profile(y, h, T, r):
    """local depth of the power-law section, written from the definition h(y) = h (1 - |2y/T|^(1/r))"""
    xi = np.minimum(np.abs(2 * y / T), 1.0)
    return h * (1 - xi ** (1 / r)) if r > 0 else np.where(xi < 1, h, 0.0)


def ind_T(h, W, href, r):
    return W * (h / href) ** r


def ind_A(h, W, href, r):
    T = ind_T(h, W, href, r)
    return quad(lambda y: depth_profile(y, h, T, r), -T / 2, T / 2, limit=200)[0]


def ind_K(h, W, href, r, n):
    T = ind_T(h, W, href, r)
    return quad(lambda y: depth_profile(y, h, T, r) ** (5 / 3), -T / 2, T / 2, limit=200)[0] / n


rng = np.random.default_rng(2026)
worst = {"A": 0, "K": 0, "hc": 0, "hn": 0, "bd": 0, "bv": 0}
for _ in range(60):
    h, W, href, r, n = rng.uniform(2, 12), rng.uniform(30, 250), rng.uniform(2, 12), rng.uniform(0.05, 0.9), rng.uniform(0.02, 0.045)
    Q, S0 = rng.uniform(50, 900), 10 ** rng.uniform(-4.5, -3)
    worst["A"] = max(worst["A"], abs(sec.area(h, W, href, r) / ind_A(h, W, href, r) - 1))
    worst["K"] = max(worst["K"], abs(sec.conveyance(h, W, href, r, n) / ind_K(h, W, href, r, n) - 1))
    # critical depth: Q^2 T / (g A^3) = 1, A by quadrature, dA/dh = T
    hc = brentq(lambda x: Q**2 * ind_T(x, W, href, r) / (G * ind_A(x, W, href, r) ** 3) - 1, 1e-3, 60)
    worst["hc"] = max(worst["hc"], abs(sec.critical_depth(Q, W, href, r) / hc - 1))
    hn = brentq(lambda x: ind_K(x, W, href, r, n) * np.sqrt(S0) - Q, 1e-3, 80)
    worst["hn"] = max(worst["hn"], abs(sec.normal_depth(Q, W, href, r, n, S0) / hn - 1))
    # bands by brute force on a 0.5 mm lateral grid: contiguous width where depth >= d, and where u > u_req
    T = ind_T(h, W, href, r)
    y = np.linspace(-T / 2, T / 2, int(T / 0.0005) + 1)
    hy = depth_profile(y, h, T, r)
    d_req = rng.uniform(1, h + 1)
    bd = (hy >= d_req).sum() * (y[1] - y[0]) if (hy >= d_req).any() else 0.0
    worst["bd"] = max(worst["bd"], abs(2 * sec.band_halfwidth_depth(d_req, h, W, href, r) - bd))
    Sf = (Q / ind_K(h, W, href, r, n)) ** 2
    u = np.sqrt(Sf) * hy ** (2 / 3) / n
    u_req = rng.uniform(0.2, 1.2) * u.max()
    bv = (u > u_req).sum() * (y[1] - y[0])
    worst["bv"] = max(worst["bv"], abs(2 * sec.band_halfwidth_velocity(u_req, Q, h, W, href, r) - bv))

report("P1", "area vs quadrature (relative)", worst["A"], 1e-6)
report("P1", "conveyance vs quadrature of h(y)^(5/3) (relative)", worst["K"], 1e-5)
report("P1", "critical depth vs root of Q^2 T = g A^3 (relative)", worst["hc"], 1e-6)
report("P1", "normal depth vs root of K sqrt(S0) = Q (relative)", worst["hn"], 1e-6)
report("P1", "depth band vs brute force, 0.5 mm grid (m)", worst["bd"], 2e-3)
report("P1", "velocity band vs brute force, 0.5 mm grid (m)", worst["bv"], 2e-3)


# ---------------------------------------------------------------- independent GVF ODE (non-prismatic)
class Reach:
    """Stations s (downstream = increasing s), bed zb, widths W, href; linear interpolation in between."""

    def __init__(self, s, zb, W, href, r, n, Q):
        self.s, self.zb, self.W, self.href, self.r, self.n, self.Q = s, zb, W, href, r, n, Q
        self.I = quad(lambda t: (1 - t ** (1 / r)) ** (5 / 3), 0, 1)[0]     # own quadrature, not the Gamma form
        self.dz = np.gradient(zb, s)

    def at(self, x):
        return (np.interp(x, self.s, self.zb), np.interp(x, self.s, self.W), np.interp(x, self.s, self.href))

    def d_ds(self, x):
        i = np.clip(np.searchsorted(self.s, x) - 1, 0, len(self.s) - 2)
        ds = self.s[i + 1] - self.s[i]
        return ((self.zb[i + 1] - self.zb[i]) / ds, (self.W[i + 1] - self.W[i]) / ds, (self.href[i + 1] - self.href[i]) / ds)

    def rhs(self, x, hv):
        h = hv[0]
        z, W, hr = self.at(x)
        dz, dW, dhr = self.d_ds(x)
        r, n, Q = self.r, self.n, self.Q
        T = W * (h / hr) ** r
        A = T * h / (1 + r)                                         # closed form of the quadrature (checked in P1)
        K = T * h ** (5 / 3) * self.I / n
        Sf = (Q / K) ** 2
        Fr2 = Q**2 * T / (G * A**3)
        dA_ds_h = A * (dW / W - r * dhr / hr)                       # change of area along s at fixed depth
        return [(-Sf - dz + Q**2 / (G * A**3) * dA_ds_h) / (1 - Fr2)]

    def solve(self, h_end):
        sol = solve_ivp(self.rhs, [self.s[-1], self.s[0]], [h_end], dense_output=True, rtol=1e-10, atol=1e-12, max_step=5.0)
        return sol.sol(self.s)[0]


def make_reach(rng, ns=51, L=1000.0):
    s = np.linspace(0, L, ns)
    W = rng.uniform(60, 160) * (1 + 0.25 * np.sin(2 * np.pi * s / L * rng.uniform(0.5, 2) + rng.uniform(0, 6)))
    d = rng.uniform(4, 9)
    S0 = 10 ** rng.uniform(-4, -3.3)
    zb = -d + S0 * (0.5 * L - s)
    href = np.maximum(-zb, 0.2)
    return s, zb, W, href, S0


worst_h = 0.0
worst_t = 0.0
for _ in range(8):
    s, zb, W, href, S0 = make_reach(rng)
    r, n, Q = rng.uniform(0.2, 0.7), rng.uniform(0.025, 0.04), rng.uniform(150, 600)
    h_end = rng.uniform(0.3, 1.5) + (-zb[-1])                       # pool above the reference depth: subcritical
    R = Reach(s, zb, W, href, r, n, Q)
    h_ode = R.solve(h_end)
    one = np.ones(1)
    h_hk, tr_hk, crit = bw.solve_profile(Q * one, zb[None], W[None], href[None], r * one, n * one, s[1] - s[0],
                                         (zb[-1] + h_end) * one, S0 * one, np.array([True]))
    assert not crit.any()
    worst_h = max(worst_h, np.abs(h_hk[0] - h_ode).max())
    # transmission from station j to the outlet: finite difference of the ODE started at j
    for j in (25, 50):
        sub = Reach(s[: j + 1], zb[: j + 1], W[: j + 1], href[: j + 1], r, n, Q)
        eps = 1e-3
        base = sub.solve(h_hk[0, j])[0]
        bump = sub.solve(h_hk[0, j] + eps)[0]
        worst_t = max(worst_t, abs((bump - base) / eps - tr_hk[0, j]))
report("P2", "hk standard step (ds 20 m) vs independent GVF ODE, 8 non-prismatic reaches (max |dh|, m)", worst_h, 5e-3)
report("P3", "hk tangent-linear transmission vs finite difference of the independent ODE (absolute)", worst_t, 5e-3)


# ---------------------------------------------------------------- P4 criteria per draw, brute force
def brute_band(h, W, href, r, mask_fn, dy=0.01):
    T = W * (h / href) ** r
    y = np.arange(-T / 2, T / 2 + dy, dy)
    hy = depth_profile(y, h, T, r)
    m = mask_fn(hy).astype(int)
    if not m.any():
        return 0.0
    edges = np.diff(np.concatenate([[0], m, [0]]))                  # longest contiguous run, not assuming symmetry
    return float((np.where(edges == -1)[0] - np.where(edges == 1)[0]).max() * dy)


def brute_criteria(x, s, w_obs, cfg):
    L = s[-1]
    d_mean, S0, n, r = x["d_mean_m"], x["bed_slope"], x["n_manning"], x["shape_r"]
    W = x["w_scale"] * w_obs
    zb = -d_mean + S0 * (0.5 * L - s)
    href = np.maximum(-zb, cfg["href_min_m"])
    res = x["reservoir_control"] > 0.5
    out = {}
    for label, Q, stage in (("med", x["Q50_m3s"], x["pool_offset_m"]), ("low", x["Q50_m3s"] * x["q95_ratio"], x["pool_offset_m"] - x["pool_drop_low_m"])):
        R = Reach(s, zb, W, href, r, n, Q)
        if res:
            h_end = stage - zb[-1]
        else:
            h_end = brentq(lambda hh: (W[-1] * (hh / href[-1]) ** r) * hh ** (5 / 3) * R.I / n * np.sqrt(S0) - Q, 1e-3, 80)
        T_end = W[-1] * (h_end / href[-1]) ** r
        if Q**2 * T_end / (G * (T_end * h_end / (1 + r)) ** 3) > 0.8:
            return None                                             # near critical: outside this check
        prof = R.solve(h_end)
        if not np.all(np.isfinite(prof)) or prof.min() <= 0.2 or prof.max() > 40:
            return None                                             # reference ODE left the subcritical branch
        Tp = W * (prof / href) ** r
        if (Q**2 * Tp / (G * (Tp * prof / (1 + r)) ** 3)).max() > 0.8:
            return None                                             # near critical somewhere: outside this check
        out[label] = prof
    bd, bv = [], []
    I = R.I
    for i in range(len(s)):
        hl, hm = out["low"][i], out["med"][i]
        bd.append(brute_band(hl, W[i], href[i], r, lambda hy: hy >= cfg["depth_min_m"]))
        Tm = W[i] * (hm / href[i]) ** r
        Sf = (x["Q50_m3s"] / (Tm * hm ** (5 / 3) * I / n)) ** 2
        bv.append(brute_band(hm, W[i], href[i], r, lambda hy: np.sqrt(Sf) * hy ** (2 / 3) / n > cfg["velocity_min_ms"]))
    bd, bv = np.array(bd), np.array(bv)
    k = int(round(cfg["zone_along_m"] / cfg["ds_m"])) + 1
    run = lambda b: any(all(b[i + j] >= cfg["zone_across_m"] for j in range(k)) for i in range(len(b) - k + 1))
    margin = min(np.abs(bd - cfg["zone_across_m"]).min(), np.abs(bv - cfg["zone_across_m"]).min())
    return {"depth_ok": run(bd), "velocity_ok": run(bv), "zone_ok": run(np.minimum(bd, bv)), "margin_m": margin}


cfg = mc.DEFAULT_CONFIG
s = np.arange(0, 1000 + 1e-9, cfg["ds_m"])
w_obs = 70 + 40 * np.sin(2 * np.pi * s / 700)
priors = {
    "d_mean_m": {"dist": "uniform", "low": 4, "high": 9}, "bed_slope": {"dist": "lognormal", "median": 2e-4, "gsd": 1.6},
    "n_manning": {"dist": "uniform", "low": 0.025, "high": 0.04}, "shape_r": {"dist": "uniform", "low": 0.2, "high": 0.7},
    "w_scale": {"dist": "uniform", "low": 0.8, "high": 1.2}, "Q50_m3s": {"dist": "uniform", "low": 60, "high": 600},
    "q95_ratio": {"dist": "uniform", "low": 0.25, "high": 0.6}, "pool_offset_m": {"dist": "uniform", "low": 0, "high": 1},
    "pool_drop_low_m": {"dist": "uniform", "low": 0, "high": 0.5}, "reservoir_control": {"dist": "bernoulli", "p": 0.5},
}
ND = 160
xs = mc.draw_inputs(priors, ND, seed=7)
hk_out = mc.evaluate(xs, s, w_obs)
mism, checked, near = [], 0, 0
both = {c: [0, 0] for c in ("depth_ok", "velocity_ok", "zone_ok")}     # checked draws with outcome False / True
for i in range(ND):
    xi = {k: float(v[i]) for k, v in xs.items()}
    b = brute_criteria(xi, s, w_obs, cfg)
    if b is None:
        continue
    checked += 1
    for c in ("depth_ok", "velocity_ok", "zone_ok"):
        both[c][int(b[c])] += 1
        if bool(hk_out[c][i]) != b[c]:
            mism.append((i, c, round(b["margin_m"], 3)))
    if b["margin_m"] < 0.05:
        near += 1
real = [m for m in mism if m[2] >= 0.05]
report("P4", f"hk.evaluate vs brute force: criteria that disagree with a band margin >= 5 cm ({checked} of {ND} draws, 3 criteria)", len(real), 0,
       f"all disagreements: {len(mism)}; draws within 5 cm of the 10 m threshold: {near}; excluded near-critical: {ND - checked}")
print("      checked draws by brute-force outcome (False/True): " + ", ".join(f"{c} {v[0]}/{v[1]}" for c, v in both.items()))
report("P4", "every criterion was tested on both outcomes, at least 10 draws each (0 = yes)",
       float(min(min(v) for v in both.values()) < 10), 0)

# ---------------------------------------------------------------- P5 Bayes
m0, s0, y, sy = 6.0, 1.5, 7.2, 0.4
post_var = 1 / (1 / s0**2 + 1 / sy**2)
post_mean = post_var * (m0 / s0**2 + y / sy**2)
x = np.random.default_rng(1).normal(m0, s0, 400_000)
w = mc.likelihood_weights({"d": x}, [{"input": "d", "value": y, "sd": sy}])
pm = np.average(x, weights=w)
pv = np.average((x - pm) ** 2, weights=w)
report("P5", "reweighting posterior mean vs conjugate normal (m)", abs(pm - post_mean), 5e-3)
report("P5", "reweighting posterior sd vs conjugate normal (m)", abs(np.sqrt(pv) - np.sqrt(post_var)), 5e-3)
xd = mc.draw_inputs({**priors, "d_mean_m": {"dist": "normal", "mean": m0, "sd": s0}}, 200_000, 3,
                    obs=[{"input": "d_mean_m", "value": y, "sd": sy}])["d_mean_m"]
report("P5", "posterior sampling mean vs conjugate normal (m)", abs(xd.mean() - post_mean), 5e-3)
report("P5", "posterior sampling sd vs conjugate normal (m)", abs(xd.std() - np.sqrt(post_var)), 5e-3)
ess = mc.effective_sample_size(np.array([1.0, 1.0, 0.0, 0.0]))
report("P5", "effective sample size of weights (1,1,0,0) = 2", abs(ess - 2), 1e-12)

# ---------------------------------------------------------------- P6 former defects D1, D2 (fixed in c788246)
# D1: a measurement of an input whose prior is a single value must replace it (posterior = the measurement).
xp = mc.draw_inputs({**priors, "d_mean_m": {"dist": "point", "value": 6.0}}, 20_000, 0,
                    obs=[{"input": "d_mean_m", "value": 9.0, "sd": 0.2}])["d_mean_m"]
report("P6", "D1 point prior 6 m, measurement 9.0 +- 0.2 m: |posterior mean - 9.0| (m)", abs(xp.mean() - 9.0), 0.02)
report("P6", "D1 same: |posterior sd - 0.2| (m)", abs(xp.std() - 0.2), 0.02)
# D2: with a Q95_m3s prior, posterior sampling must apply a q95_ratio observation like reweighting does.
pq = {**{k: v for k, v in priors.items() if k != "q95_ratio"}, "Q95_m3s": {"dist": "uniform", "low": 80, "high": 300}}
obs_q = [{"input": "q95_ratio", "value": 0.5, "sd": 0.02}]
xq = mc.draw_inputs(pq, 50_000, 0, obs=obs_q)["q95_ratio"]
x0 = mc.draw_inputs(pq, 50_000, 0)["q95_ratio"]
wq = mc.likelihood_weights({"q95_ratio": x0}, obs_q)
report("P6", "D2 q95_ratio obs 0.500 with Q95_m3s prior: |posterior-sampling mean - reweighting mean|",
       abs(xq.mean() - np.average(x0, weights=wq)), 0.005)
report("P6", "D2 same: |posterior-sampling mean - 0.500|", abs(xq.mean() - 0.5), 0.01)

# ---------------------------------------------------------------- P7 clamped transmission on H716
d = os.path.join(ROOT, "sites", "H716")
try:
    import pandas as pd
    df = pd.read_parquet(os.path.join(d, "samples.parquet"))
    wz = df["weight"].to_numpy() * df["zone_ok"].to_numpy()
    frac = df["stage_rise_frac"].to_numpy()
    crit = df["critical_control"].to_numpy()
    z = wz > 0
    share0 = float((wz * ((frac == 0) & ~crit)).sum() / max(wz.sum(), 1e-300))
    finding("P7", f"H716: share of weighted zone draws whose transmission was set to 0 without a critical section: {share0:.4f} "
                  f"({int(z.sum())} zone draws). Such draws count as net gain in the flag.")
except Exception as e:  # noqa: BLE001
    finding("P7", f"not run: {e}")

n_pass = sum(1 for _, ok in rows if ok is True)
n_fail = sum(1 for _, ok in rows if ok is False)
print(f"\n{n_pass} pass, {n_fail} fail, {sum(1 for _, ok in rows if ok is None)} findings")
