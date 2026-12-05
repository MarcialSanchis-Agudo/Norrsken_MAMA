#!/usr/bin/env node
// Block 5: evidence ledger and agents.
//
// The ledger stores nothing of its own. Every status is derived, each time, from
// sites/<id>/evidence.jsonl (append-only, hash-chained) and the current input files.
// A Need is satisfied only by an evidence entry. For model outputs the entry must have been
// computed from the inputs as they are now (same state_version); otherwise the Need reopens.
//
// Needs, evidence-gated satisfaction, leases and ranking come from Position Less Hoopers
// (vendor/plh). Agents here are deterministic commands; no language model decides anything.
//
//   node ledger/ledger.mjs status  --site <id>
//   node ledger/ledger.mjs next    --site <id>
//   node ledger/ledger.mjs run     --site <id>
//   node ledger/ledger.mjs check   --site <id>
//   node ledger/ledger.mjs observe --site <id> --measurement <id> --set name=value:sd ... --source "<text>" [--kind observation]
//   node ledger/ledger.mjs brief   --site <id>
//   node ledger/ledger.mjs explain-check --site <id> --file <text file>

import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { admitNeedProposal, satisfyNeed } from "./vendor/plh/need.mjs";
import {
  createResponsibilityOffer, activateResponsibility, completeResponsibility, releaseResponsibility
} from "./vendor/plh/responsibility.mjs";
import { rankNeedsForTeam } from "./vendor/plh/allocator.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const DEFAULT_ROOT = path.resolve(HERE, "..");
const STATE_FILES = ["site.json", "reach.csv", "discharge.csv", "priors.json"];
const MODEL_FILES = ["hk/section.py", "hk/backwater.py", "hk/montecarlo.py", "hk/nextmeas.py",
  "12_hydraulic_twin.py", "13_next_measurement.py", "measurement_catalogue.json"];
const KINDS = new Set(["observation", "model", "assumption"]);
const FIELDS = ["need", "value", "kind", "source", "retrieved_at", "by"];

const sha = (buf) => crypto.createHash("sha256").update(buf).digest("hex");
const readJson = (p) => JSON.parse(fs.readFileSync(p, "utf8"));
const siteDir = (root, site) => path.join(root, "sites", site);

// ---------------------------------------------------------------- state and evidence

// Hash of the input files and the model code: what the Monte Carlo draws depend on.
export function sampleVersion(dir) {
  const h = crypto.createHash("sha256");
  const root = path.dirname(path.dirname(path.resolve(dir)));
  for (const [base, names] of [[dir, STATE_FILES], [root, MODEL_FILES]]) {
    for (const name of names) {
      const p = path.join(base, name);
      if (fs.existsSync(p)) h.update(`${name}\0${sha(fs.readFileSync(p))}\n`);
    }
  }
  return "sha256:" + h.digest("hex");
}

// The latest evidence line of each measurement (need "measure.<id>").
function observationLines(dir) {
  const p = path.join(dir, "evidence.jsonl");
  const latest = new Map();
  if (fs.existsSync(p)) {
    for (const line of fs.readFileSync(p).toString("utf8").split("\n")) {
      if (!line.trim()) continue;
      let e; try { e = JSON.parse(line); } catch { continue; }
      if (String(e.need ?? "").startsWith("measure.") && e.value && typeof e.value === "object" && !Array.isArray(e.value)) latest.set(e.need, line);
    }
  }
  return [...latest.keys()].sort().map((need) => [need, latest.get(need)]);
}

// sampleVersion plus the measurements on record: results go stale if inputs, code or measurements change.
export function stateVersion(dir) {
  const h = crypto.createHash("sha256").update(sampleVersion(dir));
  for (const [need, line] of observationLines(dir)) h.update(Buffer.concat([Buffer.from("\n" + need + "\0"), Buffer.from(sha(Buffer.from(line, "utf8")))]));
  return "sha256:" + h.digest("hex");
}

export function readEvidence(dir) {
  const p = path.join(dir, "evidence.jsonl");
  if (!fs.existsSync(p)) return { entries: [], errors: [] };
  const lines = fs.readFileSync(p).toString("utf8").split("\n").filter((l) => l.trim().length > 0);
  const entries = [];
  const errors = [];
  let prev = null;
  lines.forEach((line, i) => {
    let e;
    try { e = JSON.parse(line); } catch { errors.push(`line ${i + 1}: not valid JSON`); prev = line; return; }
    for (const f of FIELDS) if (!(f in e)) errors.push(`line ${i + 1}: missing field ${f}`);
    if (!KINDS.has(e.kind)) errors.push(`line ${i + 1}: kind must be observation, model or assumption`);
    const expected = prev == null ? null : "sha256:" + sha(Buffer.from(prev, "utf8"));
    if ((e.prev ?? null) !== expected) errors.push(`line ${i + 1}: chain broken (an earlier entry was edited, removed or reordered)`);
    entries.push({ ...e, line: i + 1 });
    prev = line;
  });
  return { entries, errors };
}

export function appendEvidence(dir, { need, value, kind, source, by }) {
  if (!KINDS.has(kind)) throw new TypeError("kind must be observation, model or assumption");
  const p = path.join(dir, "evidence.jsonl");
  let prev = null;
  if (fs.existsSync(p)) {
    const lines = fs.readFileSync(p).toString("utf8").split("\n").filter((l) => l.trim().length > 0);
    if (lines.length) prev = "sha256:" + sha(Buffer.from(lines[lines.length - 1], "utf8"));
  }
  const entry = {
    need, value, kind, source,
    retrieved_at: new Date().toISOString().replace(/\.\d+Z$/, "Z"),
    by, state_version: stateVersion(dir), prev
  };
  fs.appendFileSync(p, JSON.stringify(entry) + "\n");
  return entry;
}

// ---------------------------------------------------------------- needs

// The class rests on the three criteria of the SeaPattern brief. Net energy is a separate flag.
const CRITERIA = ["criterion.depth", "criterion.velocity", "criterion.zone"];
const DEFS = [
  { key: "input.site", tier: "input", deps: [], objective: "Site record: verified outlet and downstream control" },
  { key: "input.reach", tier: "input", deps: [], objective: "Width along the first 1 km below the outlet" },
  { key: "input.flow_regime", tier: "input", deps: [], objective: "Median and low flow with their uncertainty" },
  { key: "input.priors", tier: "input", deps: ["input.site", "input.reach", "input.flow_regime"], objective: "A prior for every uncertain input" },
  ...CRITERIA.map((key) => ({ key, tier: "model", deps: ["input.priors"], objective: `Assess ${key.replace("criterion.", "")} criterion` })),
  { key: "class", tier: "model", deps: CRITERIA, objective: "Classify the site: suitable, unsuitable or uncertain" },
  { key: "flag.net_energy", tier: "model", deps: ["input.priors"], objective: "Net energy flag (hypothesis; not part of the class)" },
  { key: "next_measurement", tier: "model", deps: ["class"], objective: "Rank the measurements that would most reduce class uncertainty" },
  { key: "scenarios", tier: "model", deps: ["class"], objective: "Recompute the class under alternative boundary conditions and model options" }
];
const TIER = { input: { urgency: 1, importance: 1 }, model: { urgency: 0.8, importance: 0.9 }, measure: { urgency: 0.3, importance: 0.6 } };
// PLH's ranking with the weight on information gain raised to 1, so that among measurements the
// order is the information gain from Block 4 (PLAN.md section 5). Cost only breaks near-ties.
const WEIGHTS = { urgency: 0.25, importance: 0.25, informationGain: 1.0, uncertainty: 0.05, marginalCoverage: 0.30,
  independentVerification: 0.15, accidentalOverlap: 0.20, mutationRisk: 0.35 };
const COST_NUDGE = { low: 0.01, medium: 0, high: -0.01 };

function loadAgents(root) {
  const p = path.join(root, "ledger", "agents.json");
  return fs.existsSync(p) ? readJson(p).agents : [];
}

function agentsFor(key, agents) {
  return agents.filter((a) => a.satisfies.some((pat) => pat === key || (pat.endsWith(".*") && key.startsWith(pat.slice(0, -1)))));
}

export function derive(root, site) {
  const dir = siteDir(root, site);
  if (!fs.existsSync(dir)) throw new Error(`no such site folder: ${dir}`);
  const state = stateVersion(dir);
  const { entries, errors } = readEvidence(dir);
  const resultPath = path.join(dir, "result.json");
  const result = fs.existsSync(resultPath) ? readJson(resultPath) : null;
  const resultCurrent = result != null && result.state_version === state;
  const agents = loadAgents(root);

  const defs = [...DEFS];
  const measured = new Set(entries.filter((e) => e.need.startsWith("measure.")).map((e) => e.need));
  const gains = new Map();
  // measurements are worth listing while the class is uncertain, or while it rests on an assumed input
  const lastKind = (key) => { const e = entries.filter((x) => x.need === key); return e.length ? e[e.length - 1].kind : null; };
  const assumed = ["input.site", "input.reach", "input.flow_regime", "input.priors"].filter((k) => lastKind(k) === "assumption");
  if (resultCurrent && (result.class === "uncertain" || assumed.length > 0) && Array.isArray(result.next_measurements)) {
    for (const m of result.next_measurements) gains.set(`measure.${m.id}`, m);
  }
  for (const key of new Set([...gains.keys(), ...measured])) {
    const m = gains.get(key);
    defs.push({
      key, tier: "measure", deps: ["next_measurement"],
      objective: m ? `Measure: ${m.name}` : `Measure: ${key.slice("measure.".length)}`,
      gain: m ? Math.max(0, Math.min(1, m.gain_fraction_of_H ?? 0)) : 0,
      measurement: m ?? null
    });
  }

  const id = (key) => `${site}:${key}`;
  const needs = defs.map((def) => {
    const admitted = admitNeedProposal({
      goalId: `classify:${site}`,
      objective: def.objective,
      rationale: def.tier === "measure" ? "Would reduce uncertainty in the class" : "Required by the file contract in PLAN.md",
      stateVersion: state,
      coverage: { targetRefs: [site], evidenceTypes: [def.key] },
      urgency: TIER[def.tier].urgency + (COST_NUDGE[def.measurement?.cost_class] ?? 0),
      importance: TIER[def.tier].importance,
      uncertainty: def.tier === "measure" ? 1 : 0,
      expectedInformationGain: def.gain ?? 0,
      dependencies: def.deps.map(id),
      evidenceObligations: [def.key],
      createdBy: "deterministic_signal"
    }, [], { id: id(def.key) });
    if (admitted.status !== "admitted") throw new Error(`Need rejected: ${def.key}: ${admitted.errors.join("; ")}`);

    const all = entries.filter((e) => e.need === def.key);
    const valid = def.tier === "model" ? all.filter((e) => e.state_version === state) : all;
    const latest = valid.length ? valid[valid.length - 1] : null;
    const verdict = satisfyNeed(admitted.need, latest ? [latest.need] : []);
    return {
      key: def.key, tier: def.tier, need: verdict.need,
      status: verdict.satisfied ? "satisfied" : "open",
      reason: verdict.satisfied ? null : (all.length ? "evidence is for earlier inputs" : "no evidence"),
      evidence: latest ? { line: latest.line, kind: latest.kind, source: latest.source, by: latest.by, retrieved_at: latest.retrieved_at, value: latest.value } : null,
      agents: agentsFor(def.key, agents).map((a) => a.id),
      measurement: def.measurement ?? null
    };
  });

  const satisfiedIds = needs.filter((n) => n.status === "satisfied").map((n) => n.need.id);
  const open = needs.filter((n) => n.status === "open").map((n) => n.need);
  const ranked = rankNeedsForTeam(open, { satisfiedNeedIds: satisfiedIds, teamNeeds: [], weights: WEIGHTS });
  const order = ranked.map((r) => ({ key: r.need.id.slice(site.length + 1), score: Number(r.score.total.toFixed(4)) }));
  return { site, dir, state, needs, order, result, resultCurrent, chainErrors: errors, agents, entries, assumedInputs: assumed };
}

// ---------------------------------------------------------------- invariants

export function check(root, site) {
  const d = derive(root, site);
  const violations = d.chainErrors.map((e) => `evidence.jsonl ${e}`);
  const warnings = [];
  if (d.result) {
    if (!d.resultCurrent) warnings.push("result.json was computed for earlier inputs or earlier model code: it is stale until Block 3 reruns");
    const supported = (key, test) => d.entries.some((e) => e.need === key && e.state_version === d.result.state_version && test(e.value ?? {}));
    for (const [name, c] of Object.entries(d.result.criteria ?? {})) {
      if (!supported(`criterion.${name}`, (v) => v.status === c.status && v.p === c.p)) {
        violations.push(`result.json gives ${name} = ${c.status} (p ${c.p}) but no evidence entry for those inputs says so`);
      }
    }
    const nf = d.result.net_energy_flag;
    if (nf && !supported("flag.net_energy", (v) => v.status === nf.status && v.p === nf.p)) {
      violations.push(`result.json gives net energy = ${nf.status} (p ${nf.p}) but no evidence entry for those inputs says so`);
    }
    if ((d.result.criteria ?? {}).zone && d.result.p_suitable !== d.result.criteria.zone.p) {
      violations.push(`p_suitable (${d.result.p_suitable}) differs from the zone criterion (${d.result.criteria.zone.p}): the class must rest on the three brief criteria only`);
    }
    if (!supported("class", (v) => v.class === d.result.class && v.p_suitable === d.result.p_suitable)) {
      violations.push(`result.json gives class = ${d.result.class} (p ${d.result.p_suitable}) but no evidence entry for those inputs says so`);
    }
  }
  return { ok: violations.length === 0, violations, warnings };
}

// ---------------------------------------------------------------- run deterministic agents

export function run(root, site, { log = console.log, maxSteps = 12 } = {}) {
  // Log evidence for whatever Blocks 1 and 2 delivered or changed since the last run.
  if (fs.existsSync(path.join(root, "11_ingest_site.py"))) {
    const ing = spawnSync("python3", ["11_ingest_site.py", "--site", site], { cwd: root, encoding: "utf8" });
    log(`-> inputs: ${(ing.stdout || ing.stderr || "").trim().split("\n").slice(-1)[0]}`);
  }
  const tried = new Set();
  const leases = [];
  for (let step = 0; step < maxSteps; step++) {
    const d = derive(root, site);
    const byKey = new Map(d.needs.map((n) => [n.key, n]));
    let pick = null;
    for (const o of d.order) {
      const agent = d.agents.find((a) => a.kind === "deterministic" && agentsFor(o.key, [a]).length);
      if (agent && !tried.has(`${agent.id}@${d.state}`)) { pick = { n: byKey.get(o.key), agent }; break; }
    }
    if (!pick) break;
    tried.add(`${pick.agent.id}@${d.state}`);
    const t0 = new Date();
    const iso = (ms) => new Date(t0.getTime() + ms).toISOString();
    let lease = createResponsibilityOffer({
      id: `resp:${site}:${pick.n.key}:${t0.getTime()}`, need: pick.n.need, assigneeId: pick.agent.id,
      assignmentVersion: 1, authority: { execute: true }, offeredAt: iso(0), renewAfter: iso(300000), expiresAt: iso(600000)
    });
    lease = activateResponsibility(lease, iso(0));
    const cmd = pick.agent.command.map((s) => s.replaceAll("{site}", site));
    log(`-> ${pick.n.key}: ${pick.agent.id} runs ${cmd.join(" ")}`);
    const r = spawnSync(cmd[0], cmd.slice(1), { cwd: root, encoding: "utf8" });
    if (r.stdout) log(r.stdout.trimEnd().split("\n").map((l) => "   " + l).join("\n"));
    const after = derive(root, site).needs.find((n) => n.key === pick.n.key);
    const done = r.status === 0 && after.status === "satisfied";
    lease = done ? completeResponsibility(lease, new Date().toISOString())
      : releaseResponsibility(lease, new Date().toISOString(), r.status === 0 ? "no evidence written" : `command failed (exit ${r.status})`);
    if (!done) log(`   ${pick.n.key} stays open: ${lease.releaseReason}${r.stderr ? "\n   " + r.stderr.trim().split("\n").slice(-1)[0] : ""}`);
    leases.push({ need: pick.n.key, agent: pick.agent.id, status: lease.status, reason: lease.releaseReason });
  }
  const snap = snapshot(root, site, leases);
  return { leases, snapshot: snap };
}

export function snapshot(root, site, leases = []) {
  const d = derive(root, site);
  const c = check(root, site);
  const rank = new Map(d.order.map((o, i) => [o.key, { rank: i + 1, score: o.score }]));
  const snap = {
    site, state_version: d.state, derived_at: new Date().toISOString().replace(/\.\d+Z$/, "Z"),
    class: d.resultCurrent ? d.result.class : null,
    p_suitable: d.resultCurrent ? d.result.p_suitable : null,
    net_energy_flag: d.resultCurrent && d.result.net_energy_flag ? { status: d.result.net_energy_flag.status, p: d.result.net_energy_flag.p, hypothesis: true } : null,
    result_is_current: d.resultCurrent,
    provisional: d.assumedInputs.length > 0,
    assumed_inputs: d.assumedInputs,
    invariants: c,
    needs: d.needs.map((n) => ({
      key: n.key, tier: n.tier, status: n.status, reason: n.reason, agents: n.agents,
      next_rank: rank.get(n.key)?.rank ?? null, score: rank.get(n.key)?.score ?? null,
      blocked_by: n.status === "open" && !rank.has(n.key) ? n.need.dependencies.map((x) => x.slice(site.length + 1)).filter((k) => d.needs.find((m) => m.key === k)?.status !== "satisfied") : [],
      evidence: n.evidence,
      expected_information_gain: n.tier === "measure" ? n.need.expectedInformationGain : null
    })),
    last_run: leases
  };
  fs.writeFileSync(path.join(d.dir, "ledger.json"), JSON.stringify(snap, null, 2) + "\n");
  return snap;
}

// ---------------------------------------------------------------- a measurement arrives

export function observe(root, site, { measurement, sets, source, kind = "observation", by = "ledger.observe" }) {
  const dir = siteDir(root, site);
  const cat = readJson(path.join(root, "measurement_catalogue.json")).measurements.find((m) => m.id === measurement);
  if (!cat) throw new Error(`unknown measurement ${measurement}`);
  if (!source) throw new Error("a source is required");
  const values = {};
  for (const s of sets) {
    const m = /^([A-Za-z0-9_]+)=(-?[0-9.eE+-]+)(?::([0-9.eE+-]+))?$/.exec(s);
    if (!m) throw new Error(`cannot read --set ${s}; expected name=value:sd`);
    const [, name, v, sd] = m;
    if (!cat.resolves.includes(name)) throw new Error(`${measurement} does not resolve ${name} (see measurement_catalogue.json)`);
    if (sd == null || !(Number(sd) > 0)) throw new Error(`${name} needs a standard deviation: --set ${name}=${v}:<sd>`);
    values[name] = { value: Number(v), sd: Number(sd) };
  }
  if (Object.keys(values).length === 0) throw new Error("nothing to record: give at least one --set");
  // The measurement lives in the evidence log only. priors.json stays as Blocks 1 and 2 wrote it;
  // Block 3 applies the measurement as a Bayesian update of the prior draws.
  appendEvidence(dir, { need: `measure.${measurement}`, value: values, kind, source, by });
  return values;
}

// ---------------------------------------------------------------- facts for an explainer, and a check on what it wrote

export function brief(root, site) {
  const d = derive(root, site);
  if (!d.resultCurrent) return { site, current: false, note: "No current result: inputs or model code changed since the last run, or Block 3 has not run." };
  const r = d.result;
  const ev = (key) => d.needs.find((n) => n.key === key)?.evidence ?? null;
  return {
    site, current: true,
    definitions: { reach_m: 1000, depth_min_m: r.model_config.depth_min_m, velocity_min_ms: r.model_config.velocity_min_ms,
      zone_across_m: r.model_config.zone_across_m, zone_along_m: r.model_config.zone_along_m,
      low_water_exceedance_percent: 95, velocity_time_percent: 50,
      class_rule: r.class_rule, draws: r.n_draws },
    class: r.class, p_suitable: r.p_suitable, p_suitable_ci95: r.p_suitable_ci95,
    provisional: d.assumedInputs.length > 0, assumed_inputs: d.assumedInputs,
    measurements_applied: r.observations_applied ?? [], update: r.update ?? null,
    class_definition: r.class_definition,
    scenarios: (() => { const p = path.join(d.dir, "scenarios.json"); if (!fs.existsSync(p)) return null; const s = readJson(p);
      return s.state_version === d.state ? s.scenarios.map((x) => ({ id: x.id, label: x.label, p_suitable: x.p_suitable, class: x.class })) : null; })(),
    criteria: Object.fromEntries(Object.entries(r.criteria).map(([k, c]) => [k, {
      p: c.p, status: c.status, evidence_line: ev(`criterion.${k}`)?.line ?? null, kind: ev(`criterion.${k}`)?.kind ?? null }])),
    net_energy_flag: r.net_energy_flag ? { status: r.net_energy_flag.status, p: r.net_energy_flag.p, hypothesis: true, part_of_class: false,
      median_loss_over_gain: r.net_energy_flag.median_loss_over_gain, evidence_line: ev("flag.net_energy")?.line ?? null } : null,
    next_measurements: (r.next_measurements ?? []).slice(0, 3).map((m) => ({ id: m.id, name: m.name, cost_class: m.cost_class,
      gain_bits: m.gain_bits, gain_fraction_of_H: m.gain_fraction_of_H, p_resolve: m.p_resolve, resolves: m.resolves })),
    label_entropy_bits: r.information?.H_label_bits ?? null,
    inputs: d.needs.filter((n) => n.tier === "input").map((n) => ({ key: n.key, status: n.status, kind: n.evidence?.kind ?? null, source: n.evidence?.source ?? null })),
    rules_for_the_explainer: ["Use only numbers that appear in this brief.", "Say which inputs are assumptions.", "If provisional is true, say the class is provisional every time you state it.",
      "Net energy is a hypothesis reported beside the class; it never decides the class.", "Do not call a site suitable or unsuitable unless class says so."]
  };
}

function numbersIn(obj, out = []) {
  if (typeof obj === "number" && Number.isFinite(obj)) out.push(obj);
  else if (Array.isArray(obj)) obj.forEach((v) => numbersIn(v, out));
  else if (obj && typeof obj === "object") Object.values(obj).forEach((v) => numbersIn(v, out));
  return out;
}

export function explainCheck(root, site, text) {
  const b = brief(root, site);
  if (!b.current) return { ok: false, unsupported: [], note: b.note };
  const allowed = numbersIn(b);
  const tokens = [...text.matchAll(/(?<![A-Za-z_0-9.])-?\d+(?:[.,]\d+)?/g)].map((m) => m[0]);
  const unsupported = [];
  for (const tok of tokens) {
    const decimals = (tok.split(/[.,]/)[1] ?? "").length;
    const x = Number(tok.replace(",", "."));
    const hit = allowed.some((a) => [a, a * 100].some((v) => Math.abs(Number(v.toFixed(decimals)) - x) < 1e-9));
    if (!hit) unsupported.push(tok);
  }
  const wrongClass = ["suitable", "unsuitable", "uncertain"].filter((c) => c !== b.class && new RegExp(`\\bis ${c}\\b`, "i").test(text));
  return { ok: unsupported.length === 0 && wrongClass.length === 0, unsupported, wrong_class_words: wrongClass, numbers_checked: tokens.length };
}

// ---------------------------------------------------------------- command line

function parseArgs(argv) {
  const a = { _: [], set: [] };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i].startsWith("--")) {
      const k = argv[i].slice(2);
      const v = argv[i + 1] && !argv[i + 1].startsWith("--") ? argv[++i] : true;
      if (k === "set") a.set.push(v); else a[k] = v;
    } else a._.push(argv[i]);
  }
  return a;
}

function printStatus(d) {
  const rank = new Map(d.order.map((o, i) => [o.key, i + 1]));
  console.log(`${d.site}  state ${d.state.slice(7, 19)}  ${d.resultCurrent ? `class ${d.result.class} (p ${d.result.p_suitable})` : "no current result"}`
    + (d.assumedInputs.length ? `  PROVISIONAL: assumed ${d.assumedInputs.join(", ")}` : ""));
  for (const n of d.needs) {
    const tag = n.status === "satisfied" ? `satisfied  [${n.evidence.kind}, line ${n.evidence.line}]`
      : rank.has(n.key) ? `open       next #${rank.get(n.key)}: ${n.reason}` : `open       waiting on dependencies: ${n.reason}`;
    const gain = n.tier === "measure" ? `  gain ${n.need.expectedInformationGain.toFixed(3)}` : "";
    console.log(`  ${n.key.padEnd(26)} ${tag}${gain}${n.agents.length ? "  <" + n.agents.join(", ") + ">" : ""}`);
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const a = parseArgs(process.argv.slice(2));
  const cmd = a._[0];
  const root = a.root ? path.resolve(a.root) : DEFAULT_ROOT;
  if (!cmd || !a.site) { console.error("usage: ledger.mjs <status|next|run|check|observe|brief|explain-check> --site <id>"); process.exit(2); }
  try {
    if (cmd === "status") printStatus(derive(root, a.site));
    else if (cmd === "next") {
      const d = derive(root, a.site);
      if (!d.order.length) console.log("nothing open that can be worked on");
      d.order.forEach((o, i) => console.log(`${i + 1}. ${o.key}  score ${o.score}  agents: ${d.needs.find((n) => n.key === o.key).agents.join(", ") || "none registered"}`));
    } else if (cmd === "run") { run(root, a.site); printStatus(derive(root, a.site)); }
    else if (cmd === "check") {
      const c = check(root, a.site);
      c.warnings.forEach((w) => console.log("warning: " + w));
      c.violations.forEach((v) => console.log("VIOLATION: " + v));
      console.log(c.ok ? "ledger invariants hold" : `${c.violations.length} violation(s)`);
      process.exit(c.ok ? 0 : 1);
    } else if (cmd === "observe") {
      const v = observe(root, a.site, { measurement: a.measurement, sets: a.set, source: a.source, kind: a.kind ?? "observation", by: a.by ?? "ledger.observe" });
      console.log(`recorded ${a.measurement}: ${JSON.stringify(v)}; model outputs are now stale, run: node ledger/ledger.mjs run --site ${a.site}`);
    } else if (cmd === "brief") console.log(JSON.stringify(brief(root, a.site), null, 2));
    else if (cmd === "explain-check") {
      const r = explainCheck(root, a.site, fs.readFileSync(a.file, "utf8"));
      console.log(JSON.stringify(r, null, 2));
      process.exit(r.ok ? 0 : 1);
    } else { console.error(`unknown command ${cmd}`); process.exit(2); }
  } catch (e) { console.error("error: " + e.message); process.exit(1); }
}
