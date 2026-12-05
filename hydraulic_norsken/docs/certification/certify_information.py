"""Independent certification of Block 4 (hk/nextmeas.py) and the campaign plan (hk/campaign.py).

Run from the repository root:   python3 docs/certification/certify_information.py

I1 mutual information vs analytic values (binary symmetric channel, independence, determinism)
I2 weighted counts: importance weights equal to duplicating draws give the same mutual information
I3 Sobol first-order index vs analytic values
I4 resolve probability on a constructed table
I5 H716 result.json: internal consistency of the information block written by run_block4.py
I6 campaign plan: budget and one-per-site respected; greedy order as documented; gap to the exact optimum
"""
import itertools
import json
import math
import os
import sys

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from hk import campaign  # noqa: E402
from hk import nextmeas as nm  # noqa: E402

rows = []


def report(tag, name, value, tol, note=""):
    ok = bool(value <= tol)
    rows.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {tag} {name}: {value:.3e} (tol {tol:.0e}){'  ' + note if note else ''}")


def info(tag, text):
    print(f"NOTE  {tag} {text}")


H2 = lambda p: 0.0 if p in (0, 1) else -(p * math.log2(p) + (1 - p) * math.log2(1 - p))
rng = np.random.default_rng(11)
N = 2_000_000

# I1 binary symmetric channel: X uniform on 4 values, T = [X >= 2] flipped with probability e -> I = 1 - H2(e)
for e in (0.0, 0.1, 0.3):
    x = rng.integers(0, 4, N)
    t = ((x >= 2) ^ (rng.random(N) < e)).astype(int)
    code, size = nm.bin_codes(x, 8)
    mi = nm.mutual_info_bits(nm.joint_counts(t, (code,), (size,)))
    report("I1", f"MI, X uniform on 4, label flipped with e = {e} vs 1 - H2(e) (bits)", abs(mi - (1 - H2(e))), 2e-3)
x = rng.random(N)
t = (rng.random(N) < 0.3).astype(int)
code, size = nm.bin_codes(x, 8)
mi0 = nm.mutual_info_bits(nm.joint_counts(t, (code,), (size,)))
report("I1", "MI of an independent label vs 0 (bits; plug-in bias 7 cells / (2 N ln 2) = 2.5e-6)", mi0, 2e-5)

# I2 weights: duplicating each draw k_i times == weight k_i
x = rng.random(20_000)
t = (x + 0.3 * rng.standard_normal(20_000) > 0.5).astype(int)
k = rng.integers(1, 4, 20_000)
code, size = nm.bin_codes(x, 8)
mi_w = nm.mutual_info_bits(nm.joint_counts(t, (code,), (size,), w=k.astype(float)))
xd, td = np.repeat(x, k), np.repeat(t, k)
cd = np.searchsorted(np.quantile(x, np.linspace(0, 1, 9)[1:-1]), xd, side="right")      # same bin edges
mi_d = nm.mutual_info_bits(nm.joint_counts(td, (cd,), (size,)))
report("I2", "MI with integer weights vs explicit duplication (bits)", abs(mi_w - mi_d), 1e-12)

# I3 Sobol: label determined by X -> 1; independent -> 0; T = [X1 > .5] with X1 one of 2 inputs -> 1 for X1, 0 for X2
x1, x2 = rng.random(N), rng.random(N)
t = (x1 > 0.5).astype(int)
c1, s1 = nm.bin_codes(x1, 8)
c2, s2 = nm.bin_codes(x2, 8)
# tolerance: with quantile bins the edge nearest 0.5 sits ~1/(2 sqrt N) = 3.5e-4 from it, so one bin straddles the
# threshold and the binned index falls short of 1 by about that order (first run used 1e-9, which was wrong for a
# binned estimator; this tolerance was set after seeing a 2.5e-4 shortfall, and is stated as such)
report("I3", "Sobol first-order of the deciding input vs 1 (binned, 8 quantile bins)", abs(nm.sobol_first(t, c1, s1) - 1), 2e-3)
report("I3", "Sobol first-order of an irrelevant input vs 0", nm.sobol_first(t, c2, s2), 1e-4)

# I4 resolve probability: cells with p = 0.9, 0.5, 0.1, masses 0.2, 0.5, 0.3 -> resolves 0.5 (0.2 up, 0.3 down)
cnt = np.array([[200, 2500, 2700], [1800, 2500, 300]], dtype=float)  # axis 0: label 0/1; cell masses 2000, 5000, 3000
rp = nm.resolve_probability(cnt, min_cell=50)
report("I4", "resolve probability on a constructed table vs 0.5", abs(rp["p_resolve"] - 0.5), 1e-12)
report("I4", "to-suitable 0.2 and to-unsuitable 0.3", abs(rp["p_to_suitable"] - 0.2) + abs(rp["p_to_unsuitable"] - 0.3), 1e-12)

# I5 H716 result.json consistency
r = json.load(open(os.path.join(ROOT, "sites", "H716", "result.json")))
inf, meas = r["information"], r["next_measurements"]
H = inf["H_label_bits"]
p = r["p_suitable"]
report("I5", "H716 label entropy vs H2(p_suitable) (bits; p rounded to 4 decimals)", abs(H - H2(p)), 2e-3)
bad = [m["id"] for m in meas if m["gain_bits"] > H + 1e-4]
report("I5", "H716 no measurement gains more than the label entropy (count)", len(bad), 0)
ranked = [m["rank"] for m in meas]
report("I5", "H716 ranks are 1..n (0 = yes)", float(ranked != list(range(1, len(meas) + 1))), 0)
order_ok = all(meas[i]["gain_bits"] >= meas[i + 1]["gain_bits"] - nm.GAIN_TIE_BITS for i in range(len(meas) - 1))
report("I5", "H716 order by gain, ties within the documented 0.005 bits (0 = yes)", float(not order_ok), 0)
single = {m["id"]: m for m in meas if len(m["resolves"]) == 1}
for mid, m in single.items():
    mi_in = inf["inputs"][m["resolves"][0]]["mi_bits"]
    report("I5", f"H716 single-input measurement {mid}: gain = MI of {m['resolves'][0]} at 8 bins (bits)", abs(m["gain_bits"] - mi_in), 2e-4)

# I6 campaign plan vs exact optimum on random small instances
gaps, viol = [], 0
for trial in range(300):
    cands = [{"site": f"S{si}", "measurement": f"M{mi}", "gain_bits": float(rng.uniform(0, 0.4)), "cost": float(rng.choice([1, 3, 10]))}
             for si in range(rng.integers(2, 5)) for mi in range(3)]
    budget = float(rng.choice([3, 5, 10, 14]))
    chosen, _ = campaign.greedy_plan(cands, budget)
    spent = sum(c["cost"] for c in chosen)
    sites = [c["site"] for c in chosen]
    viol += (spent > budget) + (len(sites) != len(set(sites)))
    best = 0.0
    by_site = {}
    for c in cands:
        by_site.setdefault(c["site"], []).append(c)
    for pick in itertools.product(*[[None] + v for v in by_site.values()]):
        sel = [c for c in pick if c]
        if sum(c["cost"] for c in sel) <= budget:
            best = max(best, sum(c["gain_bits"] for c in sel))
    got = sum(c["gain_bits"] for c in chosen)
    gaps.append(0.0 if best == 0 else (best - got) / best)
report("I6", "campaign plan: budget exceeded or two picks at one site, 300 random instances (count)", viol, 0)
gaps = np.array(gaps)
info("I6", f"greedy vs exact optimum (same constraints): mean shortfall {100 * gaps.mean():.1f} %, worst {100 * gaps.max():.1f} %, "
           f"optimal in {100 * (gaps < 1e-12).mean():.0f} % of instances. The code documents a greedy order, not an optimum.")

print(f"\n{sum(rows)} pass, {len(rows) - sum(rows)} fail")
