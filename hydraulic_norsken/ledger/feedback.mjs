#!/usr/bin/env node
// Feedback loop: Block 3/4 results tell Blocks 1 and 2 what to fetch next, and competing agents fetch it.
//
//   1. refine needs  For a site with a current result, every input whose prior is still an ASSUMPTION and that
//                    carries information about the class (Block 4's mutual information, above the shuffled-label
//                    floor) becomes a need "refine.<input>", ranked by its share of the class entropy.
//   2. competition   Every runnable agent registered for that input (ledger/feedback_agents.json) proposes a
//                    value. Each proposal is evidence ("proposal.<input>"). A fixed rule (judge) decides:
//                      agreed      two or more proposals, all agree             -> fixed prior
//                      single_source  only one agent answered                    -> prior weighted to its value
//                      contested   the highest-grade proposals agree, a lower one does not
//                                                                               -> prior weighted to the winner
//                      unresolved  the highest-grade proposals disagree         -> nothing accepted; the measurement
//                                                                                  that resolves the input is escalated
//                    Grade = (kind, directness). The decision is evidence ("refine.<input>").
//   3. write back    An accepted value is logged as an observation, "measure.agents.<input>" with {value, sd}, the
//                    format Block 3 reads from the evidence log (hk/contract.py observations). priors.json stays as
//                    Blocks 1 and 2 wrote it. The sd carries the judge's confidence: agreed -> agreed_sd (in effect
//                    fixed); contested or single source -> the sd that gives a likelihood ratio of
//                    contested_weight / (1 - contested_weight) between the two values of a binary input. The state
//                    changes, model needs reopen, `ledger.mjs run` reweights the draws.
//   4. work list     What is left (inputs no runnable agent can refine) goes to sites/<id>/feedback.json for
//                    Blocks 1 and 2 and the field team, in information order.
//
// Nothing here edits ledger.mjs; it uses its exported functions. A language model decides nothing.
//
//   node ledger/feedback.mjs needs   --site <id>
//   node ledger/feedback.mjs compete --site <id> --input <name> [--dry-run]
//   node ledger/feedback.mjs loop    --site <id> [--dry-run] [--no-run]
//   node ledger/feedback.mjs survey  [--input reservoir_control]
// FEEDBACK_ALLOW=network:openstreetmap lets agents with that requirement run (on the Mac).

import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { derive, appendEvidence, run as ledgerRun, DEFAULT_ROOT } from "./ledger.mjs";

const readJson = (p) => JSON.parse(fs.readFileSync(p, "utf8"));
const siteDir = (root, site) => path.join(root, "sites", site);
const now = () => new Date().toISOString().replace(/\.\d+Z$/, "Z");

export function loadRegistry(root) {
  return readJson(path.join(root, "ledger", "feedback_agents.json"));
}

function allowed() {
  return new Set((process.env.FEEDBACK_ALLOW ?? "").split(",").map((s) => s.trim()).filter(Boolean));
}

export function runnable(agent, allow = allowed()) {
  return agent.kind === "deterministic" && (agent.requires ?? []).every((r) => allow.has(r));
}

// ---------------------------------------------------------------- judge

export function judge(proposals, cfg) {
  const grade = (p) => (cfg.kind_rank[p.kind] ?? 0) * 10 + (cfg.directness_rank[p.directness] ?? 0);
  const valid = proposals.filter((p) => p.value !== null && p.value !== undefined && !p.error);
  const base = { rule: { kind_rank: cfg.kind_rank, directness_rank: cfg.directness_rank, contested_weight: cfg.contested_weight },
    proposals: proposals.map((p) => ({ agent: p.agent, value: p.value ?? null, kind: p.kind ?? null, directness: p.directness ?? null,
      grade: p.value == null || p.error ? null : grade(p), error: p.error ?? null })) };
  if (!valid.length) return { ...base, status: "no_proposal", value: null, prior: null };
  const top = Math.max(...valid.map(grade));
  const topValues = [...new Set(valid.filter((p) => grade(p) === top).map((p) => JSON.stringify(p.value)))];
  if (topValues.length > 1) return { ...base, status: "unresolved", value: null, prior: null };
  const value = JSON.parse(topValues[0]);
  const unanimous = valid.every((p) => JSON.stringify(p.value) === topValues[0]);
  const binary = value === 0 || value === 1;
  // agreement needs at least two independent agents; one source alone is never taken as fixed
  if (unanimous && valid.length >= 2) return { ...base, status: "agreed", value, prior: { dist: "fixed", value } };
  const status = valid.length === 1 ? "single_source" : "contested";
  if (!binary) return { ...base, status: "unresolved", value: null, prior: null, note: `${status} non-binary input: no weighting rule` };
  const w = cfg.contested_weight;
  return { ...base, status, value, prior: { dist: "bernoulli", p: Number((value === 1 ? w : 1 - w).toFixed(6)) } };
}

// A verdict as an observation Block 3 can apply: {value, sd}. Binary inputs only (the judge refuses the rest).
export function observationFor(verdict, cfg) {
  if (verdict.status === "agreed") return { value: verdict.value, sd: cfg.agreed_sd };
  const w = cfg.contested_weight;
  // likelihood ratio between the two values of a binary input: exp(1 / (2 sd^2)) = w / (1 - w)
  return { value: verdict.value, sd: 1 / Math.sqrt(2 * Math.log(w / (1 - w))) };
}

// ---------------------------------------------------------------- refine needs from Block 3/4

const KIND_ALIASES = { measured: "observation", derived: "model" };   // as hk/contract.py

// Inputs that already carry an observation in the evidence log (any measure.* entry with an sd), as Block 3 reads them.
export function observedInputs(entries) {
  const latest = new Map();
  for (const e of entries) if (String(e.need).startsWith("measure.") && e.value && typeof e.value === "object" && !Array.isArray(e.value)) latest.set(e.need, e);
  const names = new Set();
  for (const e of latest.values()) for (const [k, v] of Object.entries(e.value)) if (v && typeof v === "object" && Number(v.sd) > 0) names.add(k);
  return names;
}

function priorKind(name, priors, site) {
  if (priors[name]?.kind) return KIND_ALIASES[priors[name].kind] ?? priors[name].kind;
  if (name === "w_scale") return "model";                         // hk.montecarlo default from reach.csv width_sd_m
  if (name === "reservoir_control") {
    const ctl = site.downstream_control?.type ?? "unknown";
    return ctl === "unknown" ? "assumption" : "observation";
  }
  return "assumption";                                            // hk.montecarlo DEFAULT_PRIORS
}

export function refineNeeds(root, site, reg = loadRegistry(root)) {
  const d = derive(root, site);
  if (!d.resultCurrent || !d.result.information) return { current: false, needs: [], derived: d };
  const priors = readJson(path.join(d.dir, "priors.json"));
  const siteJson = readJson(path.join(d.dir, "site.json"));
  const H = d.result.information.H_label_bits;
  const catalogue = readJson(path.join(root, "measurement_catalogue.json")).measurements;
  const observed = observedInputs(d.entries);
  const needs = [];
  for (const [name, info] of Object.entries(d.result.information.inputs ?? {})) {
    if (observed.has(name)) continue;                              // already refined or measured: Block 3 applies it
    const kind = priorKind(name, priors, siteJson);
    const bits = info.mi_bits ?? 0;
    if (kind !== "assumption") continue;
    if (bits < reg.judge.min_information_bits || bits <= 3 * (info.mi_shuffled_label_bits ?? 0)) continue;
    const agents = reg.agents.filter((a) => a.proposes.includes(name));
    needs.push({
      key: `refine.${name}`, input: name, prior_kind: kind,
      information_bits: bits, share_of_class_entropy: H > 0 ? Number((bits / H).toFixed(4)) : null,
      runnable_agents: agents.filter((a) => runnable(a)).map((a) => a.id),
      other_agents: agents.filter((a) => !runnable(a)).map((a) => ({ id: a.id, kind: a.kind, requires: a.requires ?? [] })),
      measurements: catalogue.filter((m) => m.resolves.includes(name)).map((m) => ({ id: m.id, cost_class: m.cost_class })),
    });
  }
  needs.sort((a, b) => b.information_bits - a.information_bits);
  return { current: true, needs, derived: d, H_label_bits: H };
}

// ---------------------------------------------------------------- competition

export function runAgents(root, site, input, reg = loadRegistry(root)) {
  const out = [];
  for (const a of reg.agents.filter((x) => x.proposes.includes(input) && runnable(x))) {
    const cmd = a.command.map((s) => s.replaceAll("{site}", site));
    const r = spawnSync(cmd[0], cmd.slice(1), { cwd: root, encoding: "utf8" });
    let p = null;
    try { p = JSON.parse((r.stdout ?? "").trim().split("\n").pop()); } catch { /* not a proposal */ }
    if (r.status !== 0 || !p || p.input !== input) {
      out.push({ agent: a.id, directness: a.directness, error: r.status !== 0 ? `exit ${r.status}: ${(r.stderr ?? "").trim().split("\n").pop()}` : "no proposal for this input" });
    } else {
      out.push({ ...p, agent: a.id, directness: a.directness });
    }
  }
  return out;
}

export function compete(root, site, input, { write = true, reg = loadRegistry(root) } = {}) {
  const dir = siteDir(root, site);
  const proposals = runAgents(root, site, input, reg);
  const verdict = judge(proposals, reg.judge);
  if (!write) return { input, verdict, proposals };
  for (const p of proposals) {
    if (p.error || p.value == null) continue;
    appendEvidence(dir, { need: `proposal.${input}`, value: { agent: p.agent, value: p.value, directness: p.directness, detail: p.detail ?? null },
      kind: p.kind, source: p.source, by: p.by ?? `agent.${p.agent}` });
  }
  const sources = proposals.filter((p) => !p.error && p.value != null).map((p) => `${p.agent}: ${p.source}`);
  appendEvidence(dir, { need: `refine.${input}`, value: { status: verdict.status, value: verdict.value, prior: verdict.prior, proposals: verdict.proposals },
    kind: "model", source: `ledger/feedback.mjs judge (rule in ledger/feedback_agents.json); ${sources.length} proposal(s)`, by: "feedback.judge" });
  if (verdict.prior) {
    const obs = observationFor(verdict, reg.judge);
    appendEvidence(dir, { need: `measure.agents.${input}`, value: { [input]: obs },
      kind: "model", source: `refine.${input} accepted by feedback judge (${verdict.status}): ${sources.join(" | ")}`, by: "feedback.judge" });
    verdict.observation = obs;
  }
  return { input, verdict, proposals };
}

// ---------------------------------------------------------------- the loop

export function loop(root, site, { write = true, runModel = true, maxRounds = 3, log = console.log } = {}) {
  const reg = loadRegistry(root);
  const first = refineNeeds(root, site, reg);
  if (!first.current) throw new Error(`${site}: no current result; run node ledger/ledger.mjs run --site ${site} first`);
  const before = { class: first.derived.result.class, p_suitable: first.derived.result.p_suitable, state_version: first.derived.state };
  const rounds = [];
  const tried = new Set();
  let current = first;
  for (let i = 0; i < maxRounds && current.current; i++) {
    const need = current.needs.find((n) => n.runnable_agents.length && !tried.has(n.input));
    if (!need) break;
    tried.add(need.input);
    log(`-> ${need.key} (${need.information_bits.toFixed(4)} bits, ${(100 * need.share_of_class_entropy).toFixed(1)} % of class entropy): `
      + `agents ${need.runnable_agents.join(", ")}`);
    const c = compete(root, site, need.input, { write, reg });
    for (const p of c.verdict.proposals) log(`   ${p.agent}: ${p.error ? "error " + p.error : `value ${JSON.stringify(p.value)} (${p.kind}, ${p.directness}, grade ${p.grade})`}`);
    log(`   judge: ${c.verdict.status}${c.verdict.prior ? ` -> prior ${JSON.stringify(c.verdict.prior)}` : ""}`);
    const round = { need: need.key, information_bits: need.information_bits, verdict: c.verdict };
    if (c.verdict.prior && write && runModel) {
      log("   inputs changed: ledger reruns the model");
      ledgerRun(root, site, { log: (s) => log("   " + s.split("\n").join("\n   ")) });
      const d = derive(root, site);
      round.after = d.resultCurrent ? { class: d.result.class, p_suitable: d.result.p_suitable } : null;
      if (round.after) log(`   class now ${round.after.class} (p ${round.after.p_suitable})`);
    }
    if (c.verdict.status === "unresolved") {
      round.escalated = need.measurements;
      log(`   escalated to measurement: ${need.measurements.map((m) => m.id).join(", ") || "none in catalogue"}`);
    }
    rounds.push(round);
    current = refineNeeds(root, site, reg);
  }
  const final = refineNeeds(root, site, reg);
  const after = final.current ? { class: final.derived.result.class, p_suitable: final.derived.result.p_suitable, state_version: final.derived.state } : null;
  const workList = (final.current ? final.needs : []).map((n) => ({
    need: n.key, information_bits: n.information_bits, share_of_class_entropy: n.share_of_class_entropy,
    who: n.other_agents.map((a) => a.id + (a.requires.length ? ` (needs ${a.requires.join(", ")})` : "")),
    or_measure: n.measurements.map((m) => `${m.id} (${m.cost_class})`),
    competition_already_run: tried.has(n.input),
  }));
  const report = { site, generated_at: now(), dry_run: !write, before, after, rounds, work_list: workList, judge: reg.judge };
  if (write) fs.writeFileSync(path.join(siteDir(root, site), "feedback.json"), JSON.stringify(report, null, 2) + "\n");
  return report;
}

// ---------------------------------------------------------------- survey: every site, no writes to site files

export function survey(root, input = "reservoir_control") {
  const reg = loadRegistry(root);
  const sites = fs.readdirSync(path.join(root, "sites")).filter((s) => fs.existsSync(path.join(root, "sites", s, "site.json")));
  const rows = sites.map((site) => {
    const proposals = runAgents(root, site, input, reg);
    const v = judge(proposals, reg.judge);
    // what Blocks 1 and 2 delivered for the same input, so a disagreement with the agents is visible
    let delivered = null;
    if (input === "reservoir_control") {
      const sj = readJson(path.join(root, "sites", site, "site.json"));
      const t = sj.downstream_control?.type ?? "unknown";
      delivered = t === "reservoir" ? 1 : t === "free" ? 0 : null;
    }
    const conflict = delivered !== null && v.value !== null && delivered !== v.value;
    return { site, status: v.status, value: v.value, prior: v.prior, delivered_by_blocks_1_2: delivered, conflict, proposals: v.proposals };
  });
  const out = { input, generated_at: now(), note: "No site file changed. Block 1 can copy accepted values into site.json downstream_control.", rows };
  fs.writeFileSync(path.join(root, "sites", `feedback_survey_${input}.json`), JSON.stringify(out, null, 2) + "\n");
  return out;
}

// ---------------------------------------------------------------- command line

function parseArgs(argv) {
  const a = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i].startsWith("--")) {
      const k = argv[i].slice(2);
      a[k] = argv[i + 1] && !argv[i + 1].startsWith("--") ? argv[++i] : true;
    } else a._.push(argv[i]);
  }
  return a;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const a = parseArgs(process.argv.slice(2));
  const root = a.root ? path.resolve(a.root) : DEFAULT_ROOT;
  const cmd = a._[0];
  try {
    if (cmd === "needs") {
      const r = refineNeeds(root, a.site);
      if (!r.current) { console.log(`${a.site}: no current result; run the ledger first`); process.exit(1); }
      console.log(`${a.site}: class entropy ${r.H_label_bits} bits; assumed inputs that weigh on the class:`);
      r.needs.forEach((n, i) => console.log(`${i + 1}. ${n.key.padEnd(26)} ${n.information_bits.toFixed(4)} bits (${(100 * n.share_of_class_entropy).toFixed(1)} %)  `
        + `agents: ${n.runnable_agents.join(", ") || "-"}  others: ${n.other_agents.map((x) => x.id).join(", ") || "-"}  measure: ${n.measurements.map((m) => m.id).join(", ") || "-"}`));
    } else if (cmd === "compete") {
      const r = compete(root, a.site, a.input, { write: !a["dry-run"] });
      console.log(JSON.stringify(r.verdict, null, 2));
    } else if (cmd === "loop") {
      const r = loop(root, a.site, { write: !a["dry-run"], runModel: !a["no-run"] });
      console.log(`\n${a.site}: ${r.before.class} (p ${r.before.p_suitable}) -> ${r.after ? `${r.after.class} (p ${r.after.p_suitable})` : "stale: run the ledger"}`);
      console.log("work list for Blocks 1 and 2 and the field team:");
      r.work_list.forEach((w, i) => console.log(`${i + 1}. ${w.need.padEnd(26)} ${(100 * w.share_of_class_entropy).toFixed(1)} %  who: ${w.who.join(", ") || "-"}  or measure: ${w.or_measure.join(", ") || "-"}`));
    } else if (cmd === "survey") {
      const r = survey(root, a.input ?? "reservoir_control");
      for (const row of r.rows) console.log(`${row.site.padEnd(15)} ${row.status.padEnd(14)} ${JSON.stringify(row.prior).padEnd(30)} `
        + `site.json: ${row.delivered_by_blocks_1_2 ?? "unknown"}${row.conflict ? "  CONFLICT with the agents" : ""}  `
        + row.proposals.map((p) => `${p.agent}=${p.error ? "err" : JSON.stringify(p.value)}`).join(" "));
    } else { console.error("usage: feedback.mjs <needs|compete|loop|survey> --site <id> [--input name] [--dry-run] [--no-run]"); process.exit(2); }
  } catch (e) { console.error("error: " + e.message); process.exit(1); }
}
