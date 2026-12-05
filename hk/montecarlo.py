"""Monte Carlo over priors for one site (Block 3).

Inputs (priors.json; anything missing takes the default below and is recorded as an assumption):

    d_mean_m          mean thalweg depth along the reach at the reference water level
    bed_slope         thalweg slope (bed falls downstream)
    n_manning         Manning roughness
    shape_r           section shape, 0 rectangle, 0.5 parabola, 1 triangle
    w_scale           multiplier on the observed widths in reach.csv
    Q50_m3s           flow exceeded 50 % of the time
    q95_ratio         Q95 / Q50, Q95 = flow exceeded 95 % of the time (or give Q95_m3s)
    pool_offset_m     median downstream pool level minus the reference level
    pool_drop_low_m   how far the pool sits below its median at low water
    reservoir_control 1 = downstream level set by a pool, 0 = free (normal depth)

Reference level: the water level at which the widths in reach.csv were observed (datum 0).

Criteria per draw (SeaPattern brief):
    depth    local depth >= 5 m at low water (Q95, low pool)
    velocity depth-averaged velocity > 1.3 m/s at median flow (Q50, median pool); velocity
             rises with Q in this model (checked in verify_block3.py), so this equals
             "exceeded at least 50 % of the time"
    zone     both hold over a contiguous band >= zone_across_m wide for >= zone_along_m
The class uses these three only: suitable = a qualifying zone exists.

Net energy is reported beside the class and never enters it: net_energy_ok = a zone exists and the
plant's loss from the stage rise is smaller than the turbines' gain. It rests on a 1D momentum
balance that is still a hypothesis (see VERIFICATION.md).
"""
import numpy as np
from scipy import stats

from . import backwater as bw
from . import section as sec

DEFAULT_CONFIG = {
    "ds_m": 20.0,
    "depth_min_m": 5.0,
    "velocity_min_ms": 1.3,
    "zone_across_m": 10.0,   # assumption: 10 m across the stream, 20 m along it
    "zone_along_m": 20.0,
    "href_min_m": 0.2,
    "C_T": 0.8,              # assumption
    "C_P": 0.35,             # assumption
    "eta_plant": 0.9,        # assumption
    "exclude_first_m": 0.0,  # scenario: ignore zones that start closer than this to the outlet
    "n_factor": 1.0,         # scenario: multiplies roughness, i.e. divides conveyance
}

DEFAULT_PRIORS = {
    "pool_offset_m": {"dist": "fixed", "value": 0.0},
    "pool_drop_low_m": {"dist": "fixed", "value": 0.0},
    "shape_r": {"dist": "uniform", "low": 0.2, "high": 0.7},
    "n_manning": {"dist": "uniform", "low": 0.025, "high": 0.040},
}

INPUT_ORDER = ["d_mean_m", "bed_slope", "n_manning", "shape_r", "w_scale", "Q50_m3s",
               "q95_ratio", "pool_offset_m", "pool_drop_low_m", "reservoir_control"]


def sample_prior(spec, n, rng):
    d = spec["dist"]
    if d in ("fixed", "point"):
        return np.full(n, float(spec["value"]))
    if d == "uniform":
        return rng.uniform(spec["low"], spec["high"], n)
    if d == "lognormal":
        return float(spec["median"]) * np.exp(np.log(float(spec["gsd"])) * rng.standard_normal(n))
    if d == "normal":
        lo, hi = spec.get("low", -np.inf), spec.get("high", np.inf)
        a, b = (lo - spec["mean"]) / spec["sd"], (hi - spec["mean"]) / spec["sd"]
        return stats.truncnorm.rvs(a, b, loc=spec["mean"], scale=spec["sd"], size=n,
                                   random_state=rng)
    if d == "triangular":
        return rng.triangular(spec["low"], spec["mode"], spec["high"], n)
    if d == "bernoulli":
        return (rng.random(n) < spec["p"]).astype(float)
    raise ValueError(f"unknown distribution {d!r}")


def resolve_priors(priors, site, reach_s, reach_w, reach_sd):
    """Fill defaults. Returns (priors, list of defaulted names)."""
    out = {k: v for k, v in priors.items() if isinstance(v, dict) and "dist" in v}
    defaulted = []
    if "q95_ratio" not in out and "Q95_m3s" not in out:
        raise ValueError("priors need q95_ratio or Q95_m3s")
    for name in ("d_mean_m", "bed_slope", "Q50_m3s"):
        if name not in out:
            raise ValueError(f"priors.json needs an entry for {name}")
    for name, spec in DEFAULT_PRIORS.items():
        if name not in out:
            out[name] = dict(spec, kind="assumption", source="hk.montecarlo default")
            defaulted.append(name)
    if "w_scale" not in out:
        rel = float(np.mean(np.asarray(reach_sd) / np.asarray(reach_w)))
        spec = ({"dist": "fixed", "value": 1.0} if rel <= 0 else
                {"dist": "normal", "mean": 1.0, "sd": rel, "low": 0.5, "high": 1.5})
        out["w_scale"] = dict(spec, kind="model", source="reach.csv width_sd_m")
        defaulted.append("w_scale")
    if "reservoir_control" not in out:
        ctl = (site.get("downstream_control") or {}).get("type", "unknown")
        spec = {"reservoir": {"dist": "fixed", "value": 1.0},
                "free": {"dist": "fixed", "value": 0.0}}.get(ctl, {"dist": "bernoulli", "p": 0.5})
        out["reservoir_control"] = dict(spec, kind="assumption" if ctl == "unknown" else "observation",
                                        source=f"site.json downstream_control = {ctl}")
        defaulted.append("reservoir_control")
    return out, defaulted


def likelihood_weights(x, obs):
    """Importance weights of prior draws given measurements: w_k = prod_i N(x_k,i ; value_i, sd_i), mean 1.
    obs: list of {input, value, sd}. Priors are independent, so this is the exact Bayesian update."""
    n = len(next(iter(x.values())))
    logw = np.zeros(n)
    for o in obs:
        logw += -0.5 * ((np.asarray(x[o["input"]]) - o["value"]) / o["sd"]) ** 2
    w = np.exp(logw - logw.max())
    return w / w.mean()


def effective_sample_size(w):
    return float(w.sum() ** 2 / (w ** 2).sum())


BINARY_INPUTS = ("reservoir_control",)
FIXED_DISTS = ("fixed", "point")


def measured_fixed_inputs(priors, obs):
    """Measured inputs whose prior is a single value. Such a prior carries no uncertainty statement, so the
    measurement replaces it (see draw_inputs); reweighting cannot do that because every prior draw is equal."""
    return sorted({o["input"] for o in obs or [] if priors.get(o["input"], {}).get("dist") in FIXED_DISTS})


def _from_measurement(name, obs, n, rng):
    """Draws from the measurements alone: Normal with the precision-weighted mean of the readings."""
    prec = np.array([1.0 / o["sd"] ** 2 for o in obs])
    mean = float((prec * np.array([o["value"] for o in obs])).sum() / prec.sum())
    if name in BINARY_INPUTS:
        return np.full(n, float(mean >= 0.5))
    return mean + rng.standard_normal(n) / np.sqrt(prec.sum())


def draw_inputs(priors, n, seed, obs=None):
    """Draw every input from its prior. With obs, a measured input is drawn from its posterior instead
    (prior times Gaussian likelihood, by resampling a large prior sample). Two special cases:
    - the prior is a single value (fixed, point): the measurement replaces it;
    - q95_ratio is measured but the priors give Q95_m3s: the pair (Q50, Q95) is resampled jointly on the ratio."""
    rng = np.random.default_rng(seed)
    by_input = {}
    for o in obs or []:
        by_input.setdefault(o["input"], []).append(o)
    joint = "q95_ratio" not in priors and "q95_ratio" in by_input
    x = {}
    for name in sorted(priors):          # fixed order -> reproducible for a given seed
        spec = priors[name]
        if joint and name in ("Q50_m3s", "Q95_m3s"):
            continue
        if name in by_input and spec["dist"] in FIXED_DISTS:
            x[name] = _from_measurement(name, by_input[name], n, rng)
        elif name in by_input:
            pool = sample_prior(spec, max(20 * n, 1_000_000), rng)
            w = likelihood_weights({name: pool}, by_input[name])
            x[name] = rng.choice(pool, size=n, replace=True, p=w / w.sum())
        else:
            x[name] = sample_prior(spec, n, rng)
    if joint:
        m = max(20 * n, 1_000_000)
        pool = {k: sample_prior(priors[k], m, rng) for k in ("Q50_m3s", "Q95_m3s")}
        pool["q95_ratio"] = np.clip(np.minimum(pool["Q95_m3s"] / pool["Q50_m3s"], 1.0), 1e-3, 1.0)
        w = likelihood_weights(pool, [o for k in pool for o in by_input.get(k, [])])
        idx = rng.choice(m, size=n, replace=True, p=w / w.sum())
        x["Q50_m3s"], x["q95_ratio"] = pool["Q50_m3s"][idx], pool["q95_ratio"][idx]
    if "q95_ratio" not in x:
        x["q95_ratio"] = np.minimum(x.pop("Q95_m3s") / x["Q50_m3s"], 1.0)
    x["q95_ratio"] = np.clip(x["q95_ratio"], 1e-3, 1.0)
    return {k: x[k] for k in INPUT_ORDER}


def _run_ok(b, need_across, k):
    """ok[:, i] = band >= need_across at stations i .. i+k-1."""
    ns = b.shape[1]
    ok = np.ones((b.shape[0], ns - k + 1), dtype=bool)
    for j in range(k):
        ok &= b[:, j:ns - k + 1 + j] >= need_across
    return ok


def evaluate(x, reach_s, reach_w, config=None):
    """Evaluate the criteria for every draw. x: dict of (N,) arrays (INPUT_ORDER)."""
    cfg = dict(DEFAULT_CONFIG, **(config or {}))
    ds = cfg["ds_m"]
    L = float(reach_s[-1])
    s = np.arange(0.0, L + 0.5 * ds, ds)
    w0 = np.interp(s, reach_s, reach_w)
    k = int(round(cfg["zone_along_m"] / ds)) + 1
    if abs((k - 1) * ds - cfg["zone_along_m"]) > 1e-9:
        raise ValueError("zone_along_m must be a multiple of ds_m")

    W = x["w_scale"][:, None] * w0[None, :]
    zb = -x["d_mean_m"][:, None] + x["bed_slope"][:, None] * (0.5 * L - s)[None, :]
    href = np.maximum(-zb, cfg["href_min_m"])
    r, n = x["shape_r"], x["n_manning"] * cfg["n_factor"]
    res = x["reservoir_control"] > 0.5
    Q50 = x["Q50_m3s"]
    Q95 = Q50 * x["q95_ratio"]

    h_med, trans, crit_med = bw.solve_profile(Q50, zb, W, href, r, n, ds,
                                              x["pool_offset_m"], x["bed_slope"], res)
    h_low, _, crit_low = bw.solve_profile(Q95, zb, W, href, r, n, ds,
                                          x["pool_offset_m"] - x["pool_drop_low_m"],
                                          x["bed_slope"], res)

    r2, Q2 = r[:, None], Q50[:, None]
    b_depth = 2.0 * sec.band_halfwidth_depth(cfg["depth_min_m"], h_low, W, href, r2)
    b_vel = 2.0 * sec.band_halfwidth_velocity(cfg["velocity_min_ms"], Q2, h_med, W, href, r2)
    if cfg["exclude_first_m"] > 0:
        near = s < cfg["exclude_first_m"]
        b_depth[:, near] = 0.0
        b_vel[:, near] = 0.0
    b_zone = np.minimum(b_depth, b_vel)

    across = cfg["zone_across_m"]
    ok_zone = _run_ok(b_zone, across, k)
    depth_ok = _run_ok(b_depth, across, k).any(axis=1)
    velocity_ok = _run_ok(b_vel, across, k).any(axis=1)
    zone_ok = ok_zone.any(axis=1)

    # turbine row at the downstream end of the qualifying zone farthest from the plant
    nrun = ok_zone.shape[1]
    last = nrun - 1 - np.argmax(ok_zone[:, ::-1], axis=1)
    j = np.where(zone_ok, last + k - 1, 0)
    rows = np.arange(len(j))
    hj, Wj, hrj = h_med[rows, j], W[rows, j], href[rows, j]
    U = Q50 / sec.area(hj, Wj, hrj, r)
    u0 = sec.local_velocity(0.0, Q50, hj, Wj, hrj, r)
    fr2 = sec.froude2(Q50, hj, Wj, hrj, r)
    frac = trans[rows, j]
    # frac = 0 means a critical section lies between the turbines and the outlet: no stage rise reaches the plant
    ratio = np.where(frac == 0.0, 0.0,
                     cfg["eta_plant"] * (U / u0) * (cfg["C_T"] / cfg["C_P"]) * frac / (1.0 - np.minimum(fr2, 0.99)))
    nan = np.full(len(j), np.nan)

    return {
        "depth_ok": depth_ok,
        "velocity_ok": velocity_ok,
        "zone_ok": zone_ok,
        "suitable": zone_ok,                               # the SeaPattern brief: depth, velocity, zone
        "net_energy_ok": zone_ok & (ratio < 1.0),          # hypothesis; reported, not part of the class
        "zone_nearest_start_m": np.where(zone_ok, s[np.argmax(ok_zone, axis=1)], nan),
        "net_energy_ratio": np.where(zone_ok, ratio, nan),
        "stage_rise_frac": np.where(zone_ok, frac, nan),
        "zone_s_m": np.where(zone_ok, s[j], nan),
        "depth_low_max_m": h_low.max(axis=1),
        "u_med_max_ms": sec.local_velocity(0.0, Q2, h_med, W, href, r2).max(axis=1),
        "band_zone_max_m": b_zone.max(axis=1),
        "critical_control": crit_med.any(axis=1) | crit_low.any(axis=1),
    }


def run(priors, reach_s, reach_w, n_draws=100_000, seed=0, config=None, chunk=20_000, obs=None):
    """Monte Carlo over the priors. With obs, over the posterior of the measured inputs."""
    x = draw_inputs(priors, n_draws, seed, obs)
    parts = []
    for a in range(0, n_draws, chunk):
        xs = {k: v[a:a + chunk] for k, v in x.items()}
        parts.append(evaluate(xs, reach_s, reach_w, config))
    out = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    return x, out
