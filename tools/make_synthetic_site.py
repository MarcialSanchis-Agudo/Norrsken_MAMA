"""Write the two synthetic sites used to develop Blocks 3 to 5 without waiting for Block 1.

synthetic_rect  rectangular prismatic channel, free outfall. Has a closed-form answer
                (normal depth), used in verify_block3.py.
synthetic_pool  varying width, curved section, downstream pool. No closed form; exercises
                every input.
Everything here is kind = assumption: these are not real places.
"""
import argparse
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from hk import contract as c

SRC = "synthetic site, tools/make_synthetic_site.py"


def A(spec):
    return dict(spec, kind="assumption", source=SRC)


SITES = {
    "synthetic_rect": {
        "site": {"id": "synthetic_rect", "name": "Synthetic rectangular channel", "river": None, "jrc_id": None,
                 "synthetic": True,
                 "plant": {"P_MW": None, "head_m": None, "turbine_type": None},
                 "outlet": {"lat": None, "lon": None, "source": SRC, "verified": False},
                 "downstream_control": {"type": "free", "level_m": None, "source": SRC}},
        "reach": [(0, 100, 5), (1000, 100, 5)],
        "priors": {
            "d_mean_m": A({"dist": "fixed", "value": 6.0}),
            "bed_slope": A({"dist": "lognormal", "median": 1.9e-4, "gsd": 1.3}),
            "n_manning": A({"dist": "uniform", "low": 0.025, "high": 0.035}),
            "shape_r": A({"dist": "fixed", "value": 0.0}),
            "Q50_m3s": A({"dist": "lognormal", "median": 900.0, "gsd": 1.1}),
            "q95_ratio": A({"dist": "uniform", "low": 0.65, "high": 0.9}),
        },
    },
    "synthetic_pool": {
        "site": {"id": "synthetic_pool", "name": "Synthetic reach above a pool", "river": None, "jrc_id": None,
                 "synthetic": True,
                 "plant": {"P_MW": None, "head_m": None, "turbine_type": None},
                 "outlet": {"lat": None, "lon": None, "source": SRC, "verified": False},
                 "downstream_control": {"type": "reservoir", "level_m": 0.0, "source": SRC}},
        "reach": [(0, 140, 12), (200, 150, 12), (400, 175, 14), (600, 160, 13), (800, 185, 15), (1000, 200, 16)],
        "priors": {
            "d_mean_m": A({"dist": "lognormal", "median": 7.0, "gsd": 1.25}),
            "bed_slope": A({"dist": "lognormal", "median": 2.0e-4, "gsd": 1.6}),
            "n_manning": A({"dist": "uniform", "low": 0.025, "high": 0.040}),
            "shape_r": A({"dist": "uniform", "low": 0.2, "high": 0.7}),
            "Q50_m3s": A({"dist": "lognormal", "median": 900.0, "gsd": 1.15}),
            "q95_ratio": A({"dist": "uniform", "low": 0.4, "high": 0.8}),
            "pool_offset_m": A({"dist": "fixed", "value": 0.0}),
            "pool_drop_low_m": A({"dist": "uniform", "low": 0.0, "high": 1.0}),
        },
    },
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--force", action="store_true", help="rewrite input files of an existing site")
    a = ap.parse_args()
    for sid, spec in SITES.items():
        d = c.site_dir(a.root, sid)
        os.makedirs(d, exist_ok=True)
        if os.path.exists(os.path.join(d, "site.json")) and not a.force:
            print(f"{sid}: exists, left as is (use --force to rewrite inputs)")
            continue
        c.write_json(os.path.join(d, "site.json"), spec["site"])
        with open(os.path.join(d, "reach.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["s_m", "width_m", "width_sd_m", "source"])
            for row in spec["reach"]:
                w.writerow([*row, SRC])
        c.write_json(os.path.join(d, "priors.json"), spec["priors"])
        for need, value in (("input.site", "site.json"), ("input.reach", "reach.csv"),
                            ("input.flow_regime", "priors.json: Q50_m3s, q95_ratio"),
                            ("input.priors", "priors.json")):
            c.append_evidence(d, need, value, "assumption", SRC, "make_synthetic_site")
        print(f"{sid}: written to {d}")


if __name__ == "__main__":
    main()
