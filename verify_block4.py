"""Checks for Block 4 (next measurement). Run: python3 verify_block4.py
Set SURD_UTILS to the folder holding the original surd.py to compare the vendored copy with it
(default: ~/Desktop/SURD/SURD/utils, or the path given on the command line).
"""
import os
import sys
import types

import numpy as np

from hk import nextmeas as nm
from hk.vendor_surd.surd_core import surd

rows = []


def report(name, resid, tol):
    ok = bool(resid <= tol)
    rows.append((name, resid, tol, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}: residual {resid:.3e} (tol {tol:.0e})")
    assert ok, name


rng = np.random.default_rng(10)
N = 1_000_000
q1, q2 = rng.integers(0, 2, N), rng.integers(0, 2, N)


def hist(target, agents, bins=2):
    h, _ = np.histogramdd(np.vstack([target, *agents]).T, bins=bins)
    return h / h.sum()


# 1. SURD example E01 (logic gates), same joint distributions as the notebook without the lag
R, S, MI, leak = surd(hist(q1, (q1, q1)))
report("E01 duplicated input: redundant(1,2) = 1 bit", abs(R[(1, 2)] - 1) + abs(R[(1,)]) + abs(R[(2,)]) + abs(S[(1, 2)]), 1e-3)
R, S, MI, leak = surd(hist(q1, (q1, q2)))
report("E01 output = input 1: unique(1) = 1 bit", abs(R[(1,)] - 1) + abs(R[(1, 2)]) + abs(R[(2,)]) + abs(S[(1, 2)]), 1e-3)
R, S, MI, leak = surd(hist(q1 ^ q2, (q1, q2)))
report("E01 exclusive OR: synergy(1,2) = 1 bit", abs(S[(1, 2)] - 1) + abs(R[(1,)]) + abs(R[(2,)]) + abs(R[(1, 2)]), 1e-3)

# 2. vendored copy against the original file
cand = [os.environ.get("SURD_UTILS"), *(sys.argv[1:2]), os.path.expanduser("~/Desktop/SURD/SURD/utils"),
        os.path.expanduser("~/mnt/SURD/SURD/utils"), "/mnt/user-data/uploads/SURD/SURD/utils"]
orig_dir = next((p for p in cand if p and os.path.exists(os.path.join(p, "surd.py"))), None)
if orig_dir:
    for mod in ("pymp", "matplotlib", "matplotlib.pyplot", "matplotlib.colors"):
        try:
            __import__(mod)
        except Exception:               # the original imports these at the top; surd() does not use them
            sys.modules[mod] = types.ModuleType(mod)
    sys.path.insert(0, orig_dir)
    import surd as original
    worst = 0.0
    for trial in range(20):
        k = rng.integers(2, 5)
        p = rng.random((2, *([rng.integers(2, 5)] * k)))
        p /= p.sum()
        a, b = surd(p.copy()), original.surd(p.copy())
        for da, db in zip(a[:3], b[:3]):
            worst = max(worst, max(abs(da[key] - db[key]) for key in da))
        worst = max(worst, abs(a[3] - b[3]))
    report(f"vendored surd() equals the original in {orig_dir}", worst, 0.0)
else:
    print("SKIP  original surd.py not found; vendored copy not compared")

# 3. internal consistency on random joint distributions
w_mi = w_sum = 0.0
for trial in range(20):
    k = int(rng.integers(2, 5)); nb = int(rng.integers(2, 5))
    cnt = rng.integers(1, 200, (2, *([nb] * k))).astype(float)
    R, S, MI, leak = surd((cnt / cnt.sum()).copy())
    for key, val in MI.items():
        drop = tuple(i for i in range(1, k + 1) if i not in key)
        w_mi = max(w_mi, abs(val - nm.mutual_info_bits(cnt.sum(axis=drop))))
    w_sum = max(w_sum, abs(sum(R.values()) + sum(S.values()) - MI[tuple(range(1, k + 1))]))
report("mutual_info_bits equals SURD's MI for every input subset", w_mi, 1e-9)
report("SURD terms sum to the joint mutual information", w_sum, 1e-9)

# 4. toy cases for the decision metrics
n = 200_000
x1, x2 = rng.random(n), rng.random(n)
t = x1 > 0.5
c1, s1 = nm.bin_codes(x1, 8); c2, s2 = nm.bin_codes(x2, 8)
report("threshold label: Sobol index of the driver = 1, of the bystander = 0",
       abs(nm.sobol_first(t, c1, s1) - 1) + nm.sobol_first(t, c2, s2), 5e-3)
r1 = nm.resolve_probability(nm.joint_counts(t, (c1,), (s1,)))["p_resolve"]
r2 = nm.resolve_probability(nm.joint_counts(t, (c2,), (s2,)))["p_resolve"]
report("threshold label: P(resolve) = 1 for the driver, 0 for the bystander", abs(r1 - 1) + r2, 5e-3)
t = (x1 > np.median(x1)) ^ (x2 > np.median(x2))   # thresholds on bin edges, so binning loses nothing
cat = [{"id": "a", "name": "a", "cost_class": "low", "resolves": ["x1"]},
       {"id": "b", "name": "b", "cost_class": "low", "resolves": ["x2"]}]
res = nm.analyse({"x1": x1, "x2": x2}, t, cat)
print(f"      XOR label: Sobol first-order sum {res['sum_sobol_first']:.4f}; single gains "
      f"{res['measurements'][0]['gain_bits']:.4f}, {res['measurements'][1]['gain_bits']:.4f} bits; "
      f"pair gain {res['pairs'][0]['gain_bits']:.4f} bits; SURD synergy {res['surd']['synergistic_bits']['x1+x2']:.4f} bits")
report("XOR label: first-order indices and single gains ~ 0, pair gain = 1 bit, all of it synergy",
       res["sum_sobol_first"] + res["measurements"][0]["gain_bits"] + abs(res["pairs"][0]["gain_bits"] - 1)
       + abs(res["surd"]["synergistic_bits"]["x1+x2"] - 1), 5e-3)

# 5. the two synthetic sites: gains bounded by the label entropy, shuffled labels carry ~0 bits
import json
here = os.path.dirname(os.path.abspath(__file__))
for sid in ("synthetic_rect", "synthetic_pool"):
    path = os.path.join(here, "sites", sid, "result.json")
    if not os.path.exists(path):
        print(f"SKIP  {sid}: no result.json (run 12_hydraulic_twin.py and 13_next_measurement.py)")
        continue
    r = json.load(open(path))
    if not r.get("information"):
        print(f"SKIP  {sid}: Block 4 has not run")
        continue
    H = r["information"]["H_label_bits"]
    gains = [m["gain_bits"] for m in r["next_measurements"]] + [p["gain_bits"] for p in r["measurement_pairs"]] \
        + [r["information"]["surd"]["joint_mi_bits"]]
    sh = [m.get("shuffled_label_bits", 0.0) for m in r["next_measurements"]] + \
         [p["shuffled_label_bits"] for p in r["measurement_pairs"]] + [r["information"]["surd"]["shuffled_label_joint_mi_bits"]]
    report(f"{sid}: no gain exceeds the label entropy ({H} bits); max gain {max(gains):.4f}", max(0.0, max(gains) - H), 0.0)
    report(f"{sid}: information left after shuffling the label (bias, bits)", max(sh), 1e-2)

# 6. campaign plan: budget respected, one measurement per site, best information per cost first
from hk import campaign
cands = [{"site": "A", "measurement": "m1", "gain_bits": 0.30, "cost": 3}, {"site": "A", "measurement": "m2", "gain_bits": 0.08, "cost": 1},
         {"site": "B", "measurement": "m1", "gain_bits": 0.10, "cost": 3}, {"site": "B", "measurement": "m3", "gain_bits": 0.05, "cost": 1},
         {"site": "C", "measurement": "m4", "gain_bits": 0.90, "cost": 10}, {"site": "D", "measurement": "m2", "gain_bits": 0.0, "cost": 1}]
chosen, left = campaign.greedy_plan(cands, 5)
picked = [(r["site"], r["measurement"]) for r in chosen]
bad = int(picked != [("A", "m1"), ("B", "m3")]) + int(sum(r["cost"] for r in chosen) > 5) + int(len({r["site"] for r in chosen}) != len(chosen))
bad += int({(r["site"], r["measurement"]): r["reason"] for r in left}[("C", "m4")] != "over budget")
report("campaign plan on a toy table: expected picks, within budget, one per site", bad, 0)

print(f"\n{sum(r[3] for r in rows)} of {len(rows)} checks passed")
