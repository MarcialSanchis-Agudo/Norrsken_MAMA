"""Cross-section model for the hydraulic twin (Block 3).

Section family: a symmetric power-law bed. With r = 1/m,

    local depth   h(y) = h * (1 - |2y/T|^(1/r)),   |y| <= T/2
    top width     T(h) = W * (h / href)^r

where h is the thalweg depth, and W is the width observed when the thalweg depth is href.
r = 0 is a rectangle (width independent of stage), r = 0.5 a parabola, r = 1 a triangle.

Flow model: each vertical carries its own Manning flow under one friction slope (no lateral
momentum exchange), so the depth-averaged velocity is u(y) = sqrt(Sf) h(y)^(2/3) / n and

    A(h) = T h / (1 + r)
    K(h) = T h^(5/3) I(r) / n,     I(r) = Gamma(1+r) Gamma(8/3) / Gamma(8/3 + r)
    Sf   = (Q / K)^2

Wetted perimeter is taken equal to the top width (wide channel).
All functions are vectorised; arguments broadcast against each other.
Every closed form here is checked in verify_block3.py.
"""
import numpy as np
from scipy.special import gamma

G = 9.81
RHO = 1000.0


def shape_integral(r, a=5.0 / 3.0):
    """I(r) = int_0^1 (1 - xi^(1/r))^a dxi. I(0) = 1."""
    r = np.asarray(r, dtype=float)
    return gamma(1.0 + r) * gamma(a + 1.0) / gamma(a + 1.0 + r)


def top_width(h, W, href, r):
    return W * (h / href) ** r


def area(h, W, href, r):
    return top_width(h, W, href, r) * h / (1.0 + r)


def conveyance(h, W, href, r, n):
    return top_width(h, W, href, r) * h ** (5.0 / 3.0) * shape_integral(r) / n


def friction_slope(Q, h, W, href, r, n):
    return (Q / conveyance(h, W, href, r, n)) ** 2


def froude2(Q, h, W, href, r):
    return Q ** 2 * top_width(h, W, href, r) / (G * area(h, W, href, r) ** 3)


def specific_energy(Q, h, W, href, r):
    return h + Q ** 2 / (2.0 * G * area(h, W, href, r) ** 2)


def critical_depth(Q, W, href, r):
    c0 = W * href ** (-r)
    return (Q ** 2 * (1.0 + r) ** 3 / (G * c0 ** 2)) ** (1.0 / (3.0 + 2.0 * r))


def normal_depth(Q, W, href, r, n, S0):
    c0 = W * href ** (-r)
    return (Q * n / (c0 * shape_integral(r) * np.sqrt(S0))) ** (1.0 / (5.0 / 3.0 + r))


def local_depth(y, h, W, href, r):
    """Depth at lateral offset y from the thalweg."""
    T = top_width(h, W, href, r)
    xi = np.clip(np.abs(2.0 * y / T), 0.0, 1.0)
    r = np.asarray(r, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        expo = np.where(r > 0, 1.0 / np.where(r > 0, r, 1.0), np.inf)
        prof = np.where(r > 0, 1.0 - xi ** expo, np.where(xi < 1.0, 1.0, 0.0))
    return h * prof


def local_velocity(y, Q, h, W, href, r):
    """Depth-averaged velocity at lateral offset y. Independent of n once Q is given."""
    T = top_width(h, W, href, r)
    hy = local_depth(y, h, W, href, r)
    return Q * hy ** (2.0 / 3.0) / (T * h ** (5.0 / 3.0) * shape_integral(r))


def band_halfwidth_depth(d_req, h, W, href, r):
    """Half-width of the central band where local depth >= d_req."""
    T = top_width(h, W, href, r)
    frac = np.clip(1.0 - d_req / h, 0.0, 1.0)
    return np.where(h >= d_req, 0.5 * T * frac ** r, 0.0)


def band_halfwidth_velocity(u_req, Q, h, W, href, r):
    """Half-width of the central band where depth-averaged velocity > u_req."""
    T = top_width(h, W, href, r)
    h_req = (u_req * T * h ** (5.0 / 3.0) * shape_integral(r) / Q) ** 1.5
    frac = np.clip(1.0 - h_req / h, 0.0, 1.0)
    return np.where(h > h_req, 0.5 * T * frac ** r, 0.0)
