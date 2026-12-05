"""Block 3 runner: Monte Carlo of the hydraulic twin for one site.

    python3 12_hydraulic_twin.py --site synthetic_pool [--draws 100000] [--seed 0]

Reads  sites/<id>/site.json, reach.csv, priors.json and the measurements in evidence.jsonl
Writes sites/<id>/samples.parquet, samples_meta.json, result.json, and appends to evidence.jsonl

Measurements (ledger.mjs observe) are applied as a Bayesian update. If the prior draws are still valid they are
reweighted, which takes a second. If too few draws carry the weight, the measured inputs are drawn from their
posterior and the twin is rerun.
"""
import argparse
import datetime as dt
import math
import os

import numpy as np
import pandas as pd

from hk import contract as c
from hk import montecarlo as mc

BY = "block3.hydraulic_twin"
ESS_MIN = 5000          # below this many effective draws, rerun from the posterior instead of reweighting


def wilson(p, n, z=1.96):
    """95 % interval for a share p estimated from n (effective) draws."""
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round(mid - half, 4), round(mid + half, 4)]


def load_or_run(d, priors, rs, rw, obs, draws, seed):
    """Returns (draws with a weight column, update record). Prior draws are reused while they are still valid."""
    sample_v, state_v = c.sample_version(d), c.state_version(d)
    spath, mpath = os.path.join(d, "samples.parquet"), os.path.join(d, "samples_meta.json")
    meta = c.read_json(mpath) if os.path.exists(mpath) and os.path.exists(spath) else {}
    same_run = meta.get("sample_version") == sample_v and meta.get("n_draws") == draws and meta.get("seed") == seed

    def save(df, kind):
        df.to_parquet(spath, index=False)
        c.write_json(mpath, {"sample_version": sample_v, "state_version": state_v, "kind": kind, "n_draws": draws, "seed": seed})

    if obs and same_run and meta.get("kind") == "posterior" and meta.get("state_version") == state_v:
        return pd.read_parquet(spath), {"method": "posterior sampling", "effective_draws": draws, "reused_draws": True}

    if same_run and meta.get("kind") == "prior":
        df, reused = pd.read_parquet(spath), True
    else:
        x, out = mc.run(priors, rs, rw, n_draws=draws, seed=seed)
        df, reused = pd.DataFrame({**x, **out}), False

    if not obs:
        df["weight"] = 1.0
        save(df, "prior")
        return df, {"method": "none", "effective_draws": draws, "reused_draws": reused}

    replaced = mc.measured_fixed_inputs(priors, obs)
    w = mc.likelihood_weights({o["input"]: df[o["input"]].to_numpy() for o in obs}, obs)
    ess = mc.effective_sample_size(w)
    if ess >= ESS_MIN and not replaced:
        df["weight"] = w
        save(df, "prior")
        return df, {"method": "reweighting", "effective_draws": int(ess), "reused_draws": reused}

    x, out = mc.run(priors, rs, rw, n_draws=draws, seed=seed, obs=obs)
    df = pd.DataFrame({**x, **out})
    df["weight"] = 1.0
    save(df, "posterior")
    note = (f"the prior of {', '.join(replaced)} was a single value, so the measurement replaces it" if replaced
            else f"reweighting left {int(ess)} effective draws, below {ESS_MIN}")
    return df, {"method": "posterior sampling", "effective_draws": draws, "reused_draws": False, "note": note,
                "fixed_priors_replaced": replaced}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--root", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--draws", type=int, default=100_000)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    d = c.site_dir(a.root, a.site)
    site = c.read_json(os.path.join(d, "site.json"))
    rs, rw, rsd = c.read_reach(os.path.join(d, "reach.csv"))
    priors, defaulted = mc.resolve_priors(c.read_json(os.path.join(d, "priors.json")), site, rs, rw, rsd)
    obs = c.observations(d)
    state = c.state_version(d)

    df, update = load_or_run(d, priors, rs, rw, obs, a.draws, a.seed)
    w = df["weight"].to_numpy()
    n_eff = update["effective_draws"]
    share = lambda mask: float((w * mask).sum() / w.sum())
    varied = [k for k in mc.INPUT_ORDER if np.ptp(df[k].to_numpy()) > 0]

    def crit(col):
        p = share(df[col].to_numpy())
        return {"p": round(p, 4), "ci95": wilson(p, n_eff), "status": c.classify(round(p, 4), ("met", "not_met", "uncertain"))}

    criteria = {"depth": crit("depth_ok"), "velocity": crit("velocity_ok"), "zone": crit("zone_ok")}

    # Net energy is a separate flag. It does not enter the class: it rests on an unverified hypothesis.
    zone = df["zone_ok"].to_numpy()
    p_zone = share(zone)
    nz_eff = p_zone * n_eff
    note = "1D momentum balance, a hypothesis: not checked against measurements. Does not enter the class."
    if nz_eff >= 100:
        pick = np.random.default_rng(a.seed).choice(int(zone.sum()), size=20_000, p=w[zone] / w[zone].sum())
        col = lambda name: df[name].to_numpy()[zone][pick]          # weighted sample of the draws with a zone
        p_net = share(df["net_energy_ok"].to_numpy()) / p_zone
        net_flag = {
            "p": round(p_net, 4), "ci95": wilson(p_net, nz_eff),
            "status": c.classify(round(p_net, 4), ("net_gain", "net_loss", "uncertain")),
            "p_meaning": "share of draws with a qualifying zone in which the turbines gain more than the plant loses",
            "p_zone_and_net_gain": round(p_net * p_zone, 4),
            "median_loss_over_gain": round(float(np.median(col("net_energy_ratio"))), 3),
            "median_stage_rise_fraction_at_outlet": round(float(np.median(col("stage_rise_frac"))), 3),
            "n_draws": int(zone.sum()), "hypothesis": True, "note": note,
        }
        zn, zf = col("zone_nearest_start_m"), col("zone_s_m")
        q = lambda v: [round(float(x), 0) for x in np.quantile(v, [0.05, 0.5, 0.95])]
        zone_location = {
            "nearest_zone_start_m_p05_p50_p95": q(zn), "farthest_zone_end_m_p05_p50_p95": q(zf),
            "share_with_a_zone_starting_within_100_m": round(float((zn < 100).mean()), 4),
            "share_with_a_zone_only_beyond_500_m": round(float((zn >= 500).mean()), 4),
            "note": "distance below the outlet, over draws with a qualifying zone; the outlet jet is not modelled",
        }
    else:
        net_flag = {"p": None, "status": "not_assessed", "n_draws": int(zone.sum()), "hypothesis": True, "note": note}
        zone_location = None

    p = criteria["zone"]["p"]
    result = {
        "site_id": a.site,
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "state_version": state,
        "n_draws": a.draws, "seed": a.seed,
        "p_suitable": p, "p_suitable_ci95": criteria["zone"]["ci95"],
        "class": c.classify(p),
        "class_definition": "the three criteria of the SeaPattern brief: a 10 m by 20 m zone with depth >= 5 m at low "
                            "water and velocity > 1.3 m/s at median flow. Net energy is not part of the class.",
        "class_rule": {"suitable_if_p_ge": c.CLASS_HI, "unsuitable_if_p_le": c.CLASS_LO},
        "criteria": criteria,
        "net_energy_flag": net_flag,
        "zone_location": zone_location,
        "observations_applied": obs,
        "update": update,
        "inputs_varied": varied,
        "inputs_defaulted": defaulted,
        "share_of_draws_with_critical_control": round(share(df["critical_control"].to_numpy()), 4),
        "model_config": mc.DEFAULT_CONFIG,
        "kind": "model",
        "next_measurements": None,
    }
    c.write_json(os.path.join(d, "result.json"), result)

    src = f"12_hydraulic_twin.py, {a.draws} draws, seed {a.seed}, update: {update['method']}"
    for name, cr in criteria.items():
        c.append_evidence(d, f"criterion.{name}", {"status": cr["status"], "p": cr["p"]}, "model", src, BY, state)
    c.append_evidence(d, "flag.net_energy", {"status": net_flag["status"], "p": net_flag["p"]}, "model", src, BY, state)
    c.append_evidence(d, "class", {"class": result["class"], "p_suitable": p}, "model", src, BY, state)

    print(f"{a.site}: p_suitable = {p} {criteria['zone']['ci95']} -> {result['class']}")
    for name, cr in criteria.items():
        print(f"  {name:11s} p = {cr['p']}  {cr['status']}")
    print(f"  net energy flag (hypothesis, not in the class): p = {net_flag['p']}  {net_flag['status']}")
    if obs:
        print(f"  measurements applied by {update['method']} ({update['effective_draws']} effective draws): "
              + ", ".join(f"{o['input']} = {o['value']} +/- {o['sd']}" for o in obs))
    print(f"  inputs varied: {', '.join(varied)}")


if __name__ == "__main__":
    main()
