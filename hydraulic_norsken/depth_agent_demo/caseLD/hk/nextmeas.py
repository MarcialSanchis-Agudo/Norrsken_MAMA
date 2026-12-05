"""Block 4: from Monte Carlo samples to the next measurement worth making.

Target: the per-draw class label (suitable or not), so its entropy is at most 1 bit.
For each uncertain input, and each measurement in the catalogue, we estimate how much knowing it
would tell us about the label:

    gain_bits  = I(label ; inputs the measurement resolves)        (mutual information)
    p_resolve  = probability that, once those inputs are known, the site leaves 'uncertain'
                 under the fixed class rule (p >= 0.8 or p <= 0.2)

Both assume the measurement pins its inputs exactly, so they are upper bounds.
SURD (Martinez-Sanchez, Arranz & Lozano-Duran) splits the joint information of the top inputs
into redundant, unique and synergistic parts; here it is used without time lags.
Baseline for comparison: first-order variance-based (Sobol) index of the label.
"""
import itertools
import math

import numpy as np

from .contract import CLASS_HI, CLASS_LO
from .vendor_surd.surd_core import surd as surd_decompose

LN2 = math.log(2.0)
GAIN_TIE_BITS = 0.005


def bin_codes(x, nbins):
    """Quantile bins (equal mass). Inputs with few distinct values keep them as categories."""
    x = np.asarray(x, dtype=float)
    u = np.unique(x)
    if len(u) <= nbins:
        return np.searchsorted(u, x), len(u)
    edges = np.quantile(x, np.linspace(0, 1, nbins + 1)[1:-1])
    return np.searchsorted(edges, x, side="right"), nbins


def joint_counts(t, codes, sizes, w=None):
    """(Weighted) counts with the target on axis 0 and one axis per input."""
    shape = (2, *sizes)
    flat = np.ravel_multi_index((np.asarray(t, dtype=int), *codes), shape)
    return np.bincount(flat, weights=w, minlength=int(np.prod(shape))).reshape(shape).astype(float)


def entropy_bits(p):
    p = np.asarray(p, dtype=float).ravel()
    p = p[p > 0]
    return float(-(p * np.log2(p)).sum())


def mutual_info_bits(counts):
    """I(T; X) in bits from joint counts, T on axis 0, all other axes taken jointly."""
    p = counts / counts.sum()
    p2 = p.reshape(p.shape[0], -1)
    return entropy_bits(p2.sum(axis=1)) + entropy_bits(p2.sum(axis=0)) - entropy_bits(p2)


def bins_for(k, n, max_bias_bits=0.005, lo=3, hi=8):
    """Bins per input so the plug-in bias (cells / (2 N ln 2)) stays under max_bias_bits."""
    cells = max_bias_bits * 2.0 * n * LN2
    return int(min(hi, max(lo, math.floor(cells ** (1.0 / k)))))


def sobol_first(t, code, size, w=None):
    """First-order variance-based index of a 0/1 label: Var(E[T | X]) / Var(T), binned."""
    t = np.asarray(t, dtype=float)
    w = np.ones(len(t)) if w is None else w
    mu = float((w * t).sum() / w.sum())
    var = mu * (1 - mu)
    if var == 0:
        return 0.0
    cnt = np.bincount(code, weights=w, minlength=size)
    mean = np.bincount(code, weights=w * t, minlength=size) / np.maximum(cnt, 1e-300)
    return float((cnt * (mean - mu) ** 2).sum() / w.sum() / var)


def resolve_probability(counts, min_cell=50):
    """Share of probability mass in cells whose conditional p clears the class rule."""
    c2 = counts.reshape(2, -1)
    tot = c2.sum(axis=0)
    use = tot >= min_cell
    p = c2[1, use] / tot[use]
    n = c2.sum()
    return {
        "p_resolve": float(tot[use][(p >= CLASS_HI) | (p <= CLASS_LO)].sum() / n),
        "p_to_suitable": float(tot[use][p >= CLASS_HI].sum() / n),
        "p_to_unsuitable": float(tot[use][p <= CLASS_LO].sum() / n),
        "mass_in_small_cells": float(tot[~use].sum() / n),
    }


def _gain(t, x, names, n, rng, nb=None, w=None):
    k = len(names)
    nb = nb or bins_for(k, n)
    codes, sizes = zip(*(bin_codes(x[v], nb) for v in names))
    cnt = joint_counts(t, codes, sizes, w)
    shuffled = joint_counts(rng.permutation(t), codes, sizes, w)
    return cnt, {"gain_bits": mutual_info_bits(cnt), "shuffled_label_bits": mutual_info_bits(shuffled),
                 "bins_per_input": nb}


def analyse(x, t, catalogue, max_surd_inputs=4, seed=0, weights=None):
    """x: dict name -> (N,) array of varied inputs. t: (N,) bool label. catalogue: list of dicts.
    weights: importance weights of the draws (mean 1) when measurements have been applied by reweighting."""
    rng = np.random.default_rng(seed)
    t = np.asarray(t, dtype=int)
    w = None if weights is None else np.asarray(weights, dtype=float) * len(t) / np.sum(weights)
    n_eff = len(t) if w is None else int(w.sum() ** 2 / (w ** 2).sum())
    n = n_eff                                  # bin counts are sized for the effective sample
    p1 = t.mean() if w is None else float((w * t).sum() / w.sum())
    H = entropy_bits([p1, 1 - p1])
    min_cell = 50 * len(t) / n_eff
    out = {"H_label_bits": H, "n_draws": len(t), "effective_draws": n_eff, "inputs": {}, "surd": None, "measurements": [], "pairs": []}
    if H < 1e-3 or not x:
        out["note"] = "label is (almost) certain: no measurement changes the class"
        return out

    for name in x:
        code, size = bin_codes(x[name], 8)
        cnt = joint_counts(t, (code,), (size,), w)
        sh = joint_counts(rng.permutation(t), (code,), (size,), w)
        out["inputs"][name] = {"mi_bits": mutual_info_bits(cnt), "mi_shuffled_label_bits": mutual_info_bits(sh),
                               "sobol_first": sobol_first(t, code, size, w)}
    by_mi = sorted(out["inputs"], key=lambda v: -out["inputs"][v]["mi_bits"])
    by_sobol = sorted(out["inputs"], key=lambda v: -out["inputs"][v]["sobol_first"])
    out["rank_by_mi"], out["rank_by_sobol"] = by_mi, by_sobol
    out["sum_sobol_first"] = float(sum(v["sobol_first"] for v in out["inputs"].values()))

    # SURD on the most informative inputs
    top = by_mi[:max_surd_inputs]
    nb = bins_for(len(top), n)
    codes, sizes = zip(*(bin_codes(x[v], nb) for v in top))
    cnt = joint_counts(t, codes, sizes, w)
    I_R, I_S, MI, leak = surd_decompose((cnt / cnt.sum()).copy())
    label = lambda key: "+".join(top[i - 1] for i in key)
    sh = joint_counts(rng.permutation(t), codes, sizes, w)
    out["surd"] = {
        "inputs": top, "bins_per_input": nb,
        "unique_bits": {label(k): float(v) for k, v in I_R.items() if len(k) == 1},
        "redundant_bits": {label(k): float(v) for k, v in I_R.items() if len(k) > 1},
        "synergistic_bits": {label(k): float(v) for k, v in I_S.items()},
        "joint_mi_bits": float(MI[tuple(range(1, len(top) + 1))]),
        "fraction_of_H_not_captured_at_this_binning": float(leak),
        "shuffled_label_joint_mi_bits": mutual_info_bits(sh),
    }

    # measurements
    varied = set(x)
    rows = {}
    for m in catalogue:
        res = [v for v in m["resolves"] if v in varied]
        row = {"id": m["id"], "name": m["name"], "cost_class": m["cost_class"], "resolves": res,
               "resolves_fixed_or_unknown": [v for v in m["resolves"] if v not in varied]}
        if res:
            cnt, g = _gain(t, x, res, n, rng, w=w)
            row.update(g)
            row["gain_fraction_of_H"] = g["gain_bits"] / H
            row.update(resolve_probability(cnt, min_cell))
        else:
            row.update({"gain_bits": 0.0, "gain_fraction_of_H": 0.0, "p_resolve": 0.0,
                        "note": "resolves no input that is uncertain at this site"})
        rows[m["id"]] = row
    # rank by gain; gains closer than the estimator's bias budget count as equal and the cheaper
    # measurement goes first
    order = {"low": 0, "medium": 1, "high": 2}
    pool = sorted(rows.values(), key=lambda r: -r["gain_bits"])
    ranked = []
    while pool:
        best = pool[0]["gain_bits"]
        tied = [r for r in pool if r["gain_bits"] >= best - GAIN_TIE_BITS]
        pick = min(tied, key=lambda r: (order.get(r["cost_class"], 9), -r["gain_bits"]))
        ranked.append(pick)
        pool.remove(pick)
    for i, r in enumerate(ranked, 1):
        r["rank"] = i
    out["measurements"] = ranked

    # pairs: what a second measurement adds. Every pair and its two members are evaluated at one
    # common binning, because gains at different bin counts are not comparable.
    active = [r for r in ranked if r["resolves"]]
    unions = {}
    for a, b in itertools.combinations(active, 2):
        u = sorted(set(a["resolves"]) | set(b["resolves"]), key=list(x).index)
        if len(u) <= 5 and len(u) > max(len(a["resolves"]), len(b["resolves"])):
            unions[(a["id"], b["id"])] = u
    if unions:
        nbp = bins_for(max(len(u) for u in unions.values()), n)
        single = {r["id"]: _gain(t, x, r["resolves"], n, rng, nbp, w)[1]["gain_bits"] for r in active}
        for (ia, ib), union in unions.items():
            cnt, g = _gain(t, x, union, n, rng, nbp, w)
            out["pairs"].append({"ids": [ia, ib], "resolves": union, "gain_bits": g["gain_bits"],
                                 "shuffled_label_bits": g["shuffled_label_bits"], "bins_per_input": nbp,
                                 "gain_fraction_of_H": g["gain_bits"] / H,
                                 "members_gain_bits_same_binning": [single[ia], single[ib]],
                                 "extra_over_best_single_bits": g["gain_bits"] - max(single[ia], single[ib]),
                                 "extra_over_sum_bits": g["gain_bits"] - single[ia] - single[ib],
                                 **resolve_probability(cnt, min_cell)})
    out["pairs"].sort(key=lambda r: -r["gain_bits"])
    return out
