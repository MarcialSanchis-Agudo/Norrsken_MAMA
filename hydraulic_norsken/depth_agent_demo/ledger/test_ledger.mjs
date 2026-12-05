// Tests for Block 5. Run: node --test ledger/test_ledger.mjs
// Works on a temporary copy of the project, so the real sites/ folder is not touched.
import assert from "node:assert/strict";
import { test, before } from "node:test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { appendEvidence, brief, check, derive, explainCheck, observe, readEvidence, run, sampleVersion, stateVersion } from "./ledger.mjs";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const ROOT = fs.mkdtempSync(path.join(os.tmpdir(), "hk-ledger-"));
const SITE = "synthetic_pool";
const dir = path.join(ROOT, "sites", SITE);
const quiet = { log: () => {} };
const status = (key) => derive(ROOT, SITE).needs.find((n) => n.key === key).status;
const py = (code) => execFileSync("python3", ["-c", code], { cwd: ROOT, encoding: "utf8" }).trim();

before(() => {
  for (const f of ["hk", "12_hydraulic_twin.py", "13_next_measurement.py", "15_scenarios.py", "11_ingest_site.py", "tools/make_synthetic_site.py", "measurement_catalogue.json"]) {
    fs.cpSync(path.join(SRC, f), path.join(ROOT, f), { recursive: true });
  }
  fs.mkdirSync(path.join(ROOT, "ledger"));
  const agents = JSON.parse(fs.readFileSync(path.join(SRC, "ledger", "agents.json"), "utf8"));
  agents.agents.find((a) => a.id === "hydraulic_twin").command.push("--draws", "20000");
  agents.agents.find((a) => a.id === "scenario_runner").command.push("--draws", "4000");
  fs.writeFileSync(path.join(ROOT, "ledger", "agents.json"), JSON.stringify(agents));
  execFileSync("python3", ["tools/make_synthetic_site.py", "--root", ROOT], { cwd: ROOT });
});

test("Python and Node agree on the state version and on the evidence chain", () => {
  assert.equal(py(`from hk import contract as c; print(c.state_version(r"${dir}"))`), stateVersion(dir));
  appendEvidence(dir, { need: "note.test", value: "from node", kind: "assumption", source: "test", by: "test" });
  py(`from hk import contract as c; c.append_evidence(r"${dir}", "note.test", "from python", "assumption", "test", "test")`);
  const ev = readEvidence(dir);
  assert.deepEqual(ev.errors, []);
  assert.equal(ev.entries.length, 6);
  const copy = dir + "_copy";                       // a measurement on a copy, so later tests start clean
  fs.cpSync(dir, copy, { recursive: true });
  appendEvidence(copy, { need: "measure.test_only", value: { n_manning: { value: 0.03, sd: 0.01 } }, kind: "assumption", source: "test", by: "test" });
  assert.equal(py(`from hk import contract as c; print(c.state_version(r"${copy}"))`), stateVersion(copy), "with a measurement on record");
  assert.notEqual(stateVersion(copy), sampleVersion(copy));
  assert.equal(readEvidence(copy).errors.length, 0);
});

test("with inputs only, model Needs are open and the twin is the next agent", () => {
  const d = derive(ROOT, SITE);
  assert.equal(status("input.priors"), "satisfied");
  assert.equal(status("criterion.depth"), "open");
  assert.ok(d.order[0].key.startsWith("criterion."));
  assert.ok(!d.order.some((o) => o.key === "class"), "class must wait for the criteria");
});

test("run: deterministic agents satisfy every model Need, each through evidence", () => {
  const r = run(ROOT, SITE, quiet);
  assert.deepEqual(r.leases.map((l) => `${l.agent}:${l.status}`).sort(), ["hydraulic_twin:completed", "next_measurement:completed", "scenario_runner:completed"]);
  assert.equal(r.leases[0].agent, "hydraulic_twin");
  const sc = JSON.parse(fs.readFileSync(path.join(dir, "scenarios.json"), "utf8"));
  assert.ok(sc.scenarios.length >= 6 && sc.scenarios[0].id === "base");
  assert.equal(status("scenarios"), "satisfied");
  for (const k of ["criterion.depth", "criterion.velocity", "criterion.zone", "flag.net_energy", "class", "next_measurement"]) {
    assert.equal(status(k), "satisfied", k);
  }
  const res = derive(ROOT, SITE).result;
  assert.equal(res.p_suitable, res.criteria.zone.p, "the class must rest on the three brief criteria only");
  assert.ok(!("net_energy" in res.criteria), "net energy is not a criterion");
  assert.equal(res.net_energy_flag.hypothesis, true);
  assert.ok(["net_gain", "net_loss", "uncertain"].includes(res.net_energy_flag.status));
  assert.ok(!derive(ROOT, SITE).needs.find((n) => n.key === "class").need.dependencies.some((d) => d.includes("net_energy")));
  assert.equal(check(ROOT, SITE).ok, true);
  assert.equal(r.snapshot.class, "uncertain");
});

test("measurement Needs are ranked by information gain", () => {
  const d = derive(ROOT, SITE);
  const gains = d.order.map((o) => d.needs.find((n) => n.key === o.key).need.expectedInformationGain);
  assert.ok(d.order.length >= 3 && d.order.every((o) => o.key.startsWith("measure.")));
  for (let i = 1; i < gains.length; i++) assert.ok(gains[i] <= gains[i - 1] + 0.02, `rank ${i + 1} has a clearly larger gain than rank ${i}`);
});

test("a criterion cannot change status without an evidence entry", () => {
  const p = path.join(dir, "result.json");
  const original = fs.readFileSync(p, "utf8");
  const r = JSON.parse(original);
  r.criteria.depth.status = r.criteria.depth.status === "met" ? "uncertain" : "met";
  fs.writeFileSync(p, JSON.stringify(r));
  const c = check(ROOT, SITE);
  assert.equal(c.ok, false);
  assert.match(c.violations.join("\n"), /depth/);
  r.class = "suitable"; r.criteria = JSON.parse(original).criteria;
  fs.writeFileSync(p, JSON.stringify(r));
  assert.match(check(ROOT, SITE).violations.join("\n"), /class = suitable/);
  const r2 = JSON.parse(original); r2.net_energy_flag.status = "net_gain";
  fs.writeFileSync(p, JSON.stringify(r2));
  assert.match(check(ROOT, SITE).violations.join("\n"), /net energy = net_gain/);
  const r3 = JSON.parse(original); r3.p_suitable = r3.net_energy_flag.p_zone_and_net_gain;
  fs.writeFileSync(p, JSON.stringify(r3));
  assert.match(check(ROOT, SITE).violations.join("\n"), /three brief criteria only/);
  fs.writeFileSync(p, original);
  assert.equal(check(ROOT, SITE).ok, true);
});

test("editing an earlier evidence entry breaks the chain", () => {
  const p = path.join(dir, "evidence.jsonl");
  const original = fs.readFileSync(p, "utf8");
  fs.writeFileSync(p, original.replace('"assumption"', '"observation"'));
  assert.equal(check(ROOT, SITE).ok, false);
  fs.writeFileSync(p, original);
  assert.equal(check(ROOT, SITE).ok, true);
});

test("an explanation may use only numbers from the brief, and not the wrong class", () => {
  const b = brief(ROOT, SITE);
  const m = b.next_measurements[0];
  const good = `The site is uncertain: ${(b.p_suitable * 100).toFixed(0)} % of ${b.definitions.draws} draws have a zone ` +
    `with at least ${b.definitions.depth_min_m} m depth and more than ${b.definitions.velocity_min_ms} m/s. ` +
    `Next: ${m.id}, ${m.gain_bits.toFixed(2)} bits, resolving the class with probability ${m.p_resolve.toFixed(2)}.`;
  assert.equal(explainCheck(ROOT, SITE, good).ok, true);
  const bad = explainCheck(ROOT, SITE, good + " Expected yield is 2.4 GWh per year.");
  assert.deepEqual(bad.unsupported, ["2.4"]);
  assert.equal(explainCheck(ROOT, SITE, "This site is suitable.").ok, false);
});

test("a new measurement reopens the model Needs; rerunning closes them on new evidence", () => {
  const before = derive(ROOT, SITE).result.p_suitable;
  const priorsBefore = fs.readFileSync(path.join(dir, "priors.json"), "utf8");
  assert.throws(() => observe(ROOT, SITE, { measurement: "echo_sounder", sets: ["d_mean_m=9.5"], source: "x" }), /needs a standard deviation/);
  observe(ROOT, SITE, { measurement: "echo_sounder", sets: ["d_mean_m=9.5:0.2", "shape_r=0.3:0.03"],
    source: "synthetic test value, not a real survey", kind: "assumption", by: "test" });
  assert.equal(fs.readFileSync(path.join(dir, "priors.json"), "utf8"), priorsBefore, "a measurement must not rewrite priors.json");
  assert.equal(status("measure.echo_sounder"), "satisfied");
  assert.equal(status("criterion.zone"), "open");
  assert.equal(status("class"), "open");
  assert.equal(brief(ROOT, SITE).current, false);
  assert.match(check(ROOT, SITE).warnings.join("\n"), /stale/);
  assert.throws(() => observe(ROOT, SITE, { measurement: "satellite_pass", sets: ["d_mean_m=5"], source: "x" }), /does not resolve/);
  run(ROOT, SITE, quiet);
  const d = derive(ROOT, SITE);
  assert.equal(status("class"), "satisfied");
  assert.equal(check(ROOT, SITE).ok, true);
  assert.notEqual(d.result.p_suitable, before);
  assert.equal(d.result.observations_applied.length, 2);
  assert.ok(["reweighting", "posterior sampling"].includes(d.result.update.method));
});

test("an agent that writes no evidence does not satisfy its Need", () => {
  const p = path.join(ROOT, "ledger", "agents.json");
  const original = fs.readFileSync(p, "utf8");
  const agents = JSON.parse(original);
  agents.agents.find((a) => a.id === "hydraulic_twin").command = ["python3", "-c", "print('done, trust me')"];
  fs.writeFileSync(p, JSON.stringify(agents));
  const pr = path.join(dir, "priors.json");
  const priors = JSON.parse(fs.readFileSync(pr, "utf8"));
  priors.n_manning = { dist: "uniform", low: 0.026, high: 0.04, kind: "assumption", source: "test" };
  fs.writeFileSync(pr, JSON.stringify(priors, null, 2));
  const r = run(ROOT, SITE, quiet);
  assert.equal(r.leases[0].status, "released");
  assert.equal(r.leases[0].reason, "no evidence written");
  assert.equal(status("criterion.depth"), "open");
  fs.writeFileSync(p, original);
});

test("editing the model code makes every model result stale", () => {
  const agentsPath = path.join(ROOT, "ledger", "agents.json");
  run(ROOT, SITE, quiet);
  assert.equal(status("class"), "satisfied");
  const p = path.join(ROOT, "12_hydraulic_twin.py");
  fs.appendFileSync(p, "\n# edited\n");
  assert.equal(status("class"), "open");
  assert.equal(status("criterion.zone"), "open");
  assert.equal(status("input.priors"), "satisfied");
  assert.match(check(ROOT, SITE).warnings.join("\n"), /stale/);
  run(ROOT, SITE, quiet);
  assert.equal(status("class"), "satisfied");
  assert.equal(check(ROOT, SITE).ok, true);
  assert.ok(fs.existsSync(agentsPath));
});
