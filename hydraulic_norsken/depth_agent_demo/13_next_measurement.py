"""Block 4 runner: rank the next measurements for one site.

    python3 13_next_measurement.py --site synthetic_pool

Reads  sites/<id>/samples.parquet, result.json, measurement_catalogue.json
Writes result.json (next_measurements, information) and appends to evidence.jsonl
"""
import argparse
import os
import sys

import pandas as pd

from hk import contract as c
from hk import nextmeas as nm

BY = "block4.next_measurement"


def rnd(o, nd=4):
    if isinstance(o, float):
        return round(o, nd)
    if isinstance(o, dict):
        return {k: rnd(v, nd) for k, v in o.items()}
    if isinstance(o, list):
        return [rnd(v, nd) for v in o]
    return o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--root", default=os.path.dirname(os.path.abspath(__file__)))
    a = ap.parse_args()
    d = c.site_dir(a.root, a.site)
    result = c.read_json(os.path.join(d, "result.json"))
    state = c.state_version(d)
    if result.get("state_version") != state:
        sys.exit(f"{a.site}: result.json was computed for different inputs; run 12_hydraulic_twin.py first")
    df = pd.read_parquet(os.path.join(d, "samples.parquet"))
    cat = c.read_json(os.path.join(a.root, "measurement_catalogue.json"))["measurements"]
    x = {k: df[k].to_numpy() for k in result["inputs_varied"]}
    weights = df["weight"].to_numpy() if "weight" in df and df["weight"].nunique() > 1 else None
    info = rnd(nm.analyse(x, df["suitable"].to_numpy(), cat, weights=weights))

    if info.get("surd"):      # drop SURD terms below 0.001 bits to keep result.json readable
        for key in ("unique_bits", "redundant_bits", "synergistic_bits"):
            info["surd"][key] = {k: v for k, v in info["surd"][key].items() if v >= 0.001}
    result["next_measurements"] = info.pop("measurements")
    result["measurement_pairs"] = info.pop("pairs")[:5]
    result["information"] = info
    c.write_json(os.path.join(d, "result.json"), result)

    top = result["next_measurements"][0] if result["next_measurements"] else None
    value = ({"top": top["id"], "gain_bits": top["gain_bits"], "p_resolve": top["p_resolve"]}
             if top else {"top": None, "note": info.get("note")})
    c.append_evidence(d, "next_measurement", value, "model",
                      f"13_next_measurement.py on samples.parquet ({info['n_draws']} draws)", BY, state)

    print(f"{a.site}: label entropy {info['H_label_bits']} bits")
    for m in result["next_measurements"]:
        print(f"  {m['rank']}. {m['id']:16s} gain {m['gain_bits']:.4f} bits ({100 * m['gain_fraction_of_H']:.1f} % of H), "
              f"P(resolves class) {m['p_resolve']:.3f}, cost {m['cost_class']}")
    if result["measurement_pairs"]:
        p = result["measurement_pairs"][0]
        print(f"  best pair: {' + '.join(p['ids'])} gain {p['gain_bits']:.4f} bits, P(resolves class) {p['p_resolve']:.3f}")


if __name__ == "__main__":
    main()
