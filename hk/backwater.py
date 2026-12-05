"""Steady gradually varied flow by the standard step method (Block 3).

Energy equation between stations i (upstream) and i+1 (downstream), spacing ds:

    z_i + E_i = z_{i+1} + E_{i+1} + 0.5 (Sf_i + Sf_{i+1}) ds,    E = h + Q^2 / (2 g A^2)

Subcritical flow: the downstream end sets the level and the march goes upstream. If no
subcritical depth satisfies the equation at a station, critical depth is used there (a control).
Vectorised over Monte Carlo draws: arrays are (N,) per draw or (N, ns) per draw and station.

Also returns trans[:, j] = d h_0 / d h_j, the fraction of a small stage rise at station j that
reaches station 0 (the plant outlet), from the tangent-linear of the same discrete equations.
"""
import numpy as np
from . import section as sec


def _resid(h, Q, z, W, href, r, n, H_next, Sf_next, ds):
    return (z + sec.specific_energy(Q, h, W, href, r) - H_next
            - 0.5 * (sec.friction_slope(Q, h, W, href, r, n) + Sf_next) * ds)


def solve_profile(Q, zb, W, href, r, n, ds, stage_end, S0_end, reservoir, n_iter=40):
    """Thalweg depth along the reach.

    Q, r, n, stage_end, S0_end : (N,)   reservoir : (N,) bool
    zb, W, href                : (N, ns) thalweg bed level, reference width, reference depth
    Downstream boundary: reservoir -> stage_end - zb[:, -1]; otherwise normal depth for S0_end.
    Returns h (N, ns), trans (N, ns), critical (N, ns) bool.
    """
    N, ns = zb.shape
    h = np.empty((N, ns))
    ratio = np.zeros((N, ns - 1))
    critical = np.zeros((N, ns), dtype=bool)

    hc = sec.critical_depth(Q, W[:, -1], href[:, -1], r)
    h_res = stage_end - zb[:, -1]
    h_free = sec.normal_depth(Q, W[:, -1], href[:, -1], r, n, S0_end)
    h_end = np.where(reservoir, h_res, h_free)
    critical[:, -1] = h_end <= hc
    h[:, -1] = np.maximum(h_end, hc)

    for i in range(ns - 2, -1, -1):
        Wn, hrn, hn = W[:, i + 1], href[:, i + 1], h[:, i + 1]
        Wi, hri, zi = W[:, i], href[:, i], zb[:, i]
        Sf_next = sec.friction_slope(Q, hn, Wn, hrn, r, n)
        H_next = zb[:, i + 1] + sec.specific_energy(Q, hn, Wn, hrn, r)
        lo = sec.critical_depth(Q, Wi, hri, r)
        hi = np.maximum(H_next - zi, lo) + 20.0
        no_root = _resid(lo, Q, zi, Wi, hri, r, n, H_next, Sf_next, ds) > 0.0
        a, b = lo.copy(), hi.copy()
        for _ in range(n_iter):
            mid = 0.5 * (a + b)
            pos = _resid(mid, Q, zi, Wi, hri, r, n, H_next, Sf_next, ds) > 0.0
            b = np.where(pos, mid, b)
            a = np.where(pos, a, mid)
        hi_sol = np.where(no_root, lo, 0.5 * (a + b))
        h[:, i] = hi_sol
        critical[:, i] = no_root

        # tangent-linear: d h_i / d h_{i+1}
        k = 2.0 * (5.0 / 3.0 + r)
        Sf_i = sec.friction_slope(Q, hi_sol, Wi, hri, r, n)
        num = (1.0 - sec.froude2(Q, hn, Wn, hrn, r)) - 0.5 * ds * k * Sf_next / hn
        den = (1.0 - sec.froude2(Q, hi_sol, Wi, hri, r)) + 0.5 * ds * k * Sf_i / hi_sol
        # a negative step ratio is an overshoot of the 20 m step near critical flow: nothing is transmitted
        ratio[:, i] = np.where(no_root | critical[:, i + 1], 0.0, np.maximum(num / den, 0.0))

    trans = np.ones((N, ns))
    trans[:, 1:] = np.cumprod(ratio, axis=1)
    return h, trans, critical
