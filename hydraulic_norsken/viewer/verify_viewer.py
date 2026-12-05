"""Check that the JavaScript solver in the viewer reproduces the Python twin.
Run from the project folder: python3 viewer/verify_viewer.py   (needs node)
"""
import json, os, subprocess, sys, tempfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from hk import backwater as bw, contract as c, montecarlo as mc, section as sec

cases = []
for sid in ("synthetic_rect", "synthetic_pool"):
    d = c.site_dir(ROOT, sid); site = c.read_json(d + "/site.json"); rs, rw, rsd = c.read_reach(d + "/reach.csv")
    pri, _ = mc.resolve_priors(c.read_json(d + "/priors.json"), site, rs, rw, rsd)
    x = mc.draw_inputs(pri, 300, 11)
    out = mc.evaluate(x, rs, rw)
    s = np.arange(0, 1001, 20.0); w0 = np.interp(s, rs, rw)
    W = x["w_scale"][:, None] * w0; zb = -x["d_mean_m"][:, None] + x["bed_slope"][:, None] * (500 - s); hr = np.maximum(-zb, 0.2)
    hmed, tr, _ = bw.solve_profile(x["Q50_m3s"], zb, W, hr, x["shape_r"], x["n_manning"], 20.0, x["pool_offset_m"], x["bed_slope"], x["reservoir_control"] > 0.5)
    for i in range(300):
        cases.append({"reach_s": rs, "reach_w": rw, "p": {k: float(v[i]) for k, v in x.items()},
                      "h_med": hmed[i].tolist(), "trans": tr[i].tolist(),
                      "zone_ok": bool(out["zone_ok"][i]), "suitable": bool(out["suitable"][i]), "net_ok": bool(out["net_energy_ok"][i]), "depth_ok": bool(out["depth_ok"][i]), "velocity_ok": bool(out["velocity_ok"][i]),
                      "ratio": None if np.isnan(out["net_energy_ratio"][i]) else float(out["net_energy_ratio"][i]),
                      "band": float(out["band_zone_max_m"][i]), "u_max": float(out["u_med_max_ms"][i]), "d_max": float(out["depth_low_max_m"][i])})
gam = [[r, float(sec.shape_integral(r))] for r in np.linspace(0, 1, 21)]
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
    json.dump({"cases": cases, "gamma": gam}, f); path = f.name
js = r"""
const T = require(process.argv[1]); const D = JSON.parse(require('fs').readFileSync(process.argv[2]));
let dh = 0, dt = 0, dr = 0, db = 0, du = 0, dd = 0, flags = 0, dI = 0;
for (const [r, v] of D.gamma) dI = Math.max(dI, Math.abs(T.shapeI(r) - v));
for (const c of D.cases) {
  const e = T.evaluate(c.p, c.reach_s, c.reach_w);
  e.hMed.forEach((h, i) => { dh = Math.max(dh, Math.abs(h - c.h_med[i])); dt = Math.max(dt, Math.abs(e.trans[i] - c.trans[i])); });
  if (e.zoneOk !== c.zone_ok || e.zoneOk !== c.suitable || e.netOk !== c.net_ok || e.depthOk !== c.depth_ok || e.velOk !== c.velocity_ok) flags++;
  if (c.ratio !== null && e.zoneOk) dr = Math.max(dr, Math.abs(e.ratio - c.ratio));
  db = Math.max(db, Math.abs(Math.max(...e.bZone) - c.band)); du = Math.max(du, Math.abs(Math.max(...e.uThal) - c.u_max)); dd = Math.max(dd, Math.abs(Math.max(...e.hLow) - c.d_max));
}
console.log(JSON.stringify({ cases: D.cases.length, shape_integral: dI, depth_profile_m: dh, transmission: dt, loss_over_gain: dr, band_m: db, velocity_ms: du, depth_low_m: dd, criteria_mismatches: flags }));
"""
res = json.loads(subprocess.run(["node", "-e", js, os.path.join(HERE, "twin_solver.js"), path], capture_output=True, text=True, check=True).stdout)
print("JavaScript solver against Python, max absolute differences:")
for k, v in res.items():
    print(f"  {k}: {v:.3e}" if isinstance(v, float) else f"  {k}: {v}")
ok = res["criteria_mismatches"] == 0 and all(v < 1e-7 for k, v in res.items() if isinstance(v, float))
print("PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
