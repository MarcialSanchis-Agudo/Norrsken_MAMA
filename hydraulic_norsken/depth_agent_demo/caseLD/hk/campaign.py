"""Where to go next, across sites: choose measurements under a budget.

Each candidate is one measurement at one site, with the information it is expected to give about that site's
class (bits, from Block 4) and a cost in units. The plan takes candidates in order of information per unit cost,
at most one measurement per site in a round, until the budget is spent. Gains from two measurements at one site
do not add, which is why a round takes one per site.
"""


def greedy_plan(candidates, budget):
    """candidates: list of dicts with site, measurement, gain_bits, cost. Returns (chosen, left_out)."""
    order = sorted(candidates, key=lambda r: (-r["gain_bits"] / r["cost"], r["cost"], r["site"], r["measurement"]))
    chosen, left, used, spent = [], [], set(), 0.0
    for r in order:
        if r["gain_bits"] <= 0:
            left.append(dict(r, reason="no expected information"))
        elif r["site"] in used:
            left.append(dict(r, reason="site already has a measurement in this round"))
        elif spent + r["cost"] > budget:
            left.append(dict(r, reason="over budget"))
        else:
            chosen.append(r)
            used.add(r["site"])
            spent += r["cost"]
    return chosen, left
