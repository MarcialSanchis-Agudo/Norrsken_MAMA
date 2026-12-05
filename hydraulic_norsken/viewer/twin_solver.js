// Hydraulic twin, JavaScript port of hk/section.py, hk/backwater.py and hk/montecarlo.py (evaluate).
// The class uses zoneOk only (the three criteria of the brief). netOk is a separate flag resting on a hypothesis.
// One parameter set at a time. Checked against the Python code by viewer/verify_viewer.py.
const TWIN = (() => {
  const G = 9.81;
  const LG = [0.99999999999980993, 676.5203681218851, -1259.1392167224028, 771.32342877765313,
    -176.61502916214059, 12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7];
  function gamma(x) {
    if (x < 0.5) return Math.PI / (Math.sin(Math.PI * x) * gamma(1 - x));
    x -= 1;
    let a = LG[0];
    const t = x + 7.5;
    for (let i = 1; i < 9; i++) a += LG[i] / (x + i);
    return Math.sqrt(2 * Math.PI) * Math.pow(t, x + 0.5) * Math.exp(-t) * a;
  }
  const shapeI = (r) => gamma(1 + r) * gamma(8 / 3) / gamma(8 / 3 + r);
  const topW = (h, W, hr, r) => W * Math.pow(h / hr, r);
  const area = (h, W, hr, r) => topW(h, W, hr, r) * h / (1 + r);
  const conv = (h, W, hr, r, n, I) => topW(h, W, hr, r) * Math.pow(h, 5 / 3) * I / n;
  const sf = (Q, h, W, hr, r, n, I) => Math.pow(Q / conv(h, W, hr, r, n, I), 2);
  const fr2 = (Q, h, W, hr, r) => { const A = area(h, W, hr, r); return Q * Q * topW(h, W, hr, r) / (G * A * A * A); };
  const energy = (Q, h, W, hr, r) => { const A = area(h, W, hr, r); return h + Q * Q / (2 * G * A * A); };
  const hCrit = (Q, W, hr, r) => Math.pow(Q * Q * Math.pow(1 + r, 3) / (G * Math.pow(W * Math.pow(hr, -r), 2)), 1 / (3 + 2 * r));
  const hNorm = (Q, W, hr, r, n, S0, I) => Math.pow(Q * n / (W * Math.pow(hr, -r) * I * Math.sqrt(S0)), 1 / (5 / 3 + r));
  function localDepth(y, h, W, hr, r) {
    const xi = Math.min(1, Math.abs(2 * y / topW(h, W, hr, r)));
    return r > 0 ? h * (1 - Math.pow(xi, 1 / r)) : (xi < 1 ? h : 0);
  }
  const localVel = (y, Q, h, W, hr, r, I) => Q * Math.pow(localDepth(y, h, W, hr, r), 2 / 3) / (topW(h, W, hr, r) * Math.pow(h, 5 / 3) * I);
  const bandDepth = (d, h, W, hr, r) => h >= d ? 0.5 * topW(h, W, hr, r) * Math.pow(Math.max(0, 1 - d / h), r) : 0;
  function bandVel(u, Q, h, W, hr, r, I) {
    const T = topW(h, W, hr, r);
    const hreq = Math.pow(u * T * Math.pow(h, 5 / 3) * I / Q, 1.5);
    return h > hreq ? 0.5 * T * Math.pow(1 - hreq / h, r) : 0;
  }

  // standard step, marching upstream from the downstream control
  function profile(Q, zb, W, hr, r, n, ds, stageEnd, S0, reservoir) {
    const ns = zb.length, I = shapeI(r), h = new Array(ns), ratio = new Array(ns - 1).fill(0), crit = new Array(ns).fill(false);
    const e = ns - 1, hc = hCrit(Q, W[e], hr[e], r);
    const hEnd = reservoir ? stageEnd - zb[e] : hNorm(Q, W[e], hr[e], r, n, S0, I);
    crit[e] = hEnd <= hc;
    h[e] = Math.max(hEnd, hc);
    const k = 2 * (5 / 3 + r);
    for (let i = ns - 2; i >= 0; i--) {
      const hn = h[i + 1], sfN = sf(Q, hn, W[i + 1], hr[i + 1], r, n, I), HN = zb[i + 1] + energy(Q, hn, W[i + 1], hr[i + 1], r);
      const f = (x) => zb[i] + energy(Q, x, W[i], hr[i], r) - HN - 0.5 * (sf(Q, x, W[i], hr[i], r, n, I) + sfN) * ds;
      const lo = hCrit(Q, W[i], hr[i], r);
      let a = lo, b = Math.max(HN - zb[i], lo) + 20;
      const noRoot = f(lo) > 0;
      for (let it = 0; it < 40; it++) { const m = 0.5 * (a + b); if (f(m) > 0) b = m; else a = m; }
      h[i] = noRoot ? lo : 0.5 * (a + b);
      crit[i] = noRoot;
      const num = (1 - fr2(Q, hn, W[i + 1], hr[i + 1], r)) - 0.5 * ds * k * sfN / hn;
      const den = (1 - fr2(Q, h[i], W[i], hr[i], r)) + 0.5 * ds * k * sf(Q, h[i], W[i], hr[i], r, n, I) / h[i];
      ratio[i] = (noRoot || crit[i + 1]) ? 0 : Math.max(num / den, 0);
    }
    const trans = new Array(ns).fill(1);
    for (let j = 1; j < ns; j++) trans[j] = trans[j - 1] * ratio[j - 1];
    return { h, trans, crit };
  }

  const CFG = { ds: 20, depthMin: 5, velMin: 1.3, across: 10, along: 20, hrefMin: 0.2, CT: 0.8, CP: 0.35, eta: 0.9 };

  function interp(x, xs, ys) {
    if (x <= xs[0]) return ys[0];
    for (let i = 1; i < xs.length; i++) if (x <= xs[i]) return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - xs[i - 1]) / (xs[i] - xs[i - 1]);
    return ys[ys.length - 1];
  }

  // p: d_mean_m, bed_slope, n_manning, shape_r, w_scale, Q50_m3s, q95_ratio, pool_offset_m, pool_drop_low_m, reservoir_control
  function evaluate(p, reachS, reachW, cfg = CFG) {
    const L = reachS[reachS.length - 1], ns = Math.round(L / cfg.ds) + 1, r = p.shape_r, n = p.n_manning, I = shapeI(r);
    const s = [], W = [], zb = [], hr = [];
    for (let i = 0; i < ns; i++) {
      s.push(i * cfg.ds);
      W.push(p.w_scale * interp(s[i], reachS, reachW));
      zb.push(-p.d_mean_m + p.bed_slope * (0.5 * L - s[i]));
      hr.push(Math.max(-zb[i], cfg.hrefMin));
    }
    const res = p.reservoir_control > 0.5, Q50 = p.Q50_m3s, Q95 = Q50 * p.q95_ratio;
    const med = profile(Q50, zb, W, hr, r, n, cfg.ds, p.pool_offset_m, p.bed_slope, res);
    const low = profile(Q95, zb, W, hr, r, n, cfg.ds, p.pool_offset_m - p.pool_drop_low_m, p.bed_slope, res);
    const bDepth = [], bVel = [], bZone = [], uThal = [];
    for (let i = 0; i < ns; i++) {
      bDepth.push(2 * bandDepth(cfg.depthMin, low.h[i], W[i], hr[i], r));
      bVel.push(2 * bandVel(cfg.velMin, Q50, med.h[i], W[i], hr[i], r, I));
      bZone.push(Math.min(bDepth[i], bVel[i]));
      uThal.push(localVel(0, Q50, med.h[i], W[i], hr[i], r, I));
    }
    const k = Math.round(cfg.along / cfg.ds) + 1;
    const run = (b) => { const ok = []; for (let i = 0; i + k <= ns; i++) { let good = true; for (let j = 0; j < k; j++) if (!(b[i + j] >= cfg.across)) good = false; ok.push(good); } return ok; };
    const okZone = run(bZone), depthOk = run(bDepth).some(Boolean), velOk = run(bVel).some(Boolean), zoneOk = okZone.some(Boolean);
    let j = 0, ratio = NaN, frac = NaN;
    if (zoneOk) {
      j = okZone.lastIndexOf(true) + k - 1;
      const U = Q50 / area(med.h[j], W[j], hr[j], r);
      frac = med.trans[j];
      ratio = frac === 0 ? 0 : cfg.eta * (U / uThal[j]) * (cfg.CT / cfg.CP) * frac / (1 - Math.min(fr2(Q50, med.h[j], W[j], hr[j], r), 0.99));
    }
    return { s, W, zb, hr, r, n, I, Q50, Q95, hMed: med.h, hLow: low.h, trans: med.trans, bDepth, bVel, bZone, uThal,
      okZone, depthOk, velOk, zoneOk, netOk: zoneOk && ratio < 1, k, j, ratio, frac, zoneS: zoneOk ? s[j] : NaN,
      stageMed: med.h.map((h, i) => zb[i] + h), stageLow: low.h.map((h, i) => zb[i] + h),
      critical: med.crit.some(Boolean) || low.crit.some(Boolean) };
  }
  return { G, gamma, shapeI, topW, area, localDepth, localVel, bandDepth, bandVel, hCrit, hNorm, profile, evaluate, CFG, interp };
})();
if (typeof module !== "undefined") module.exports = TWIN;
