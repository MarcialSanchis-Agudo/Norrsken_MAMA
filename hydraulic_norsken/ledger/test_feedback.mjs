// Tests for the feedback loop.   node --test ledger/test_feedback.mjs
// Real sites are only read. Writes happen in a temporary copy of the project.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { judge, loadRegistry, refineNeeds, runAgents, compete, observationFor } from "./feedback.mjs";
import { spawnSync } from "node:child_process";
import { derive, readEvidence, check } from "./ledger.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const cfg = loadRegistry(ROOT).judge;
const P = (agent, value, kind = "model", directness = "direct") => ({ agent, value, kind, directness });

test("judge: unanimous -> agreed, fixed prior", () => {
  const v = judge([P("a", 0), P("b", 0, "model", "proxy")], cfg);
  assert.equal(v.status, "agreed");
  assert.deepEqual(v.prior, { dist: "fixed", value: 0 });
});

test("judge: direct beats proxy at equal kind -> contested, weighted prior", () => {
  const v = judge([P("levels", 1, "model", "direct"), P("topology", 0, "model", "proxy")], cfg);
  assert.equal(v.status, "contested");
  assert.equal(v.value, 1);
  assert.deepEqual(v.prior, { dist: "bernoulli", p: cfg.contested_weight });
});

test("judge: observation beats model", () => {
  const v = judge([P("gauge", 0, "observation", "proxy"), P("levels", 1, "model", "direct")], cfg);
  assert.equal(v.status, "contested");
  assert.equal(v.value, 0);
});

test("judge: top-grade disagreement -> unresolved, nothing accepted", () => {
  const v = judge([P("a", 1), P("b", 0)], cfg);
  assert.equal(v.status, "unresolved");
  assert.equal(v.prior, null);
});

test("judge: abstentions and errors do not count", () => {
  assert.equal(judge([P("a", null), { agent: "b", error: "exit 1" }], cfg).status, "no_proposal");
  const one = judge([P("a", null), P("b", 1)], cfg);
  assert.equal(one.status, "single_source", "one answer is never taken as agreement");
  assert.deepEqual(one.prior, { dist: "bernoulli", p: cfg.contested_weight });
});

test("agents on real sites (read only): Sollefteå agreed free; Moforsen contested, pool wins", () => {
  const h716 = judge(runAgents(ROOT, "H716", "reservoir_control"), cfg);
  assert.equal(h716.status, "agreed");
  assert.equal(h716.value, 0);
  const h385 = judge(runAgents(ROOT, "H385", "reservoir_control"), cfg);
  assert.equal(h385.status, "contested");
  assert.equal(h385.value, 1);
});

test("refine needs (read only): only assumed inputs, ranked by information; reservoir_control listed iff still assumed", () => {
  const r = refineNeeds(ROOT, "H716");
  if (!r.current) return; // result stale on this machine: nothing to rank
  for (let i = 1; i < r.needs.length; i++) assert.ok(r.needs[i - 1].information_bits >= r.needs[i].information_bits);
  assert.ok(r.needs.every((x) => x.prior_kind === "assumption"));
  const priors = JSON.parse(fs.readFileSync(path.join(ROOT, "sites", "H716", "priors.json"), "utf8"));
  const listed = r.needs.some((x) => x.input === "reservoir_control");
  assert.equal(listed, !priors.reservoir_control || priors.reservoir_control.kind === "assumption");
});

test("observation from a verdict: Block 3's reweighting gives ~1 when agreed, 0.9 when contested (50/50 prior)", () => {
  const agreed = observationFor({ status: "agreed", value: 0 }, cfg);
  const contested = observationFor({ status: "contested", value: 1 }, cfg);
  const py = `
import json, numpy as np
from hk import montecarlo as mc
x = (np.arange(200000) % 2).astype(float)            # exact 50/50 binary prior draws
out = {}
for name, o in json.loads(${JSON.stringify(JSON.stringify({ agreed, contested }))}).items():
    w = mc.likelihood_weights({"r": x}, [{"input": "r", "value": o["value"], "sd": o["sd"]}])
    out[name] = float((w * (x == o["value"])).sum() / w.sum())
print(json.dumps(out))`;
  const r = spawnSync("python3", ["-c", py], { cwd: ROOT, encoding: "utf8" });
  assert.equal(r.status, 0, r.stderr);
  const post = JSON.parse(r.stdout.trim());
  assert.ok(post.agreed > 1 - 1e-12, `agreed posterior ${post.agreed}`);
  assert.ok(Math.abs(post.contested - cfg.contested_weight) < 1e-9, `contested posterior ${post.contested}`);
});

test("write-back in a copy: evidence only, priors.json untouched, Block 3 reads it, model needs reopen", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "hn-feedback-"));
  for (const f of ["hk", "ledger", "measurement_catalogue.json", "run_block3.py", "run_block4.py"]) {
    fs.cpSync(path.join(ROOT, f), path.join(tmp, f), { recursive: true });
  }
  const sd = path.join(tmp, "sites", "H716");
  fs.mkdirSync(sd, { recursive: true });
  for (const f of fs.readdirSync(path.join(ROOT, "sites", "H716"))) {
    if (!/\.(xls|png|parquet)$/.test(f)) fs.copyFileSync(path.join(ROOT, "sites", "H716", f), path.join(sd, f));
  }
  // Blocks 1 and 2 never set reservoir_control: drop it if an older loop wrote it into priors.json
  const pp = path.join(sd, "priors.json");
  const p0 = JSON.parse(fs.readFileSync(pp, "utf8"));
  delete p0.reservoir_control;
  fs.writeFileSync(pp, JSON.stringify(p0, null, 2) + "\n");
  const priorsBefore = fs.readFileSync(pp);
  const before = derive(tmp, "H716");

  const c = compete(tmp, "H716", "reservoir_control");
  assert.equal(c.verdict.status, "agreed");
  assert.deepEqual(fs.readFileSync(pp), priorsBefore, "priors.json is never edited");
  const ev = readEvidence(sd);
  assert.deepEqual(ev.errors, []);
  assert.deepEqual(ev.entries.slice(-4).map((e) => e.need),
    ["proposal.reservoir_control", "proposal.reservoir_control", "refine.reservoir_control", "measure.agents.reservoir_control"]);
  assert.deepEqual(ev.entries.at(-1).value, { reservoir_control: { value: 0, sd: cfg.agreed_sd } });

  // the Python side (what Block 3 runs) sees it as an observation
  const r = spawnSync("python3", ["-c", "import json,sys; from hk import contract as c; print(json.dumps(c.observations(sys.argv[1])))", sd],
    { cwd: tmp, encoding: "utf8" });
  assert.equal(r.status, 0, r.stderr);
  const obs = JSON.parse(r.stdout.trim());
  assert.ok(obs.some((o) => o.input === "reservoir_control" && o.value === 0 && o.sd === cfg.agreed_sd && o.from === "measure.agents.reservoir_control"));

  const after = derive(tmp, "H716");
  assert.notEqual(after.state, before.state, "an observation changes the state");
  assert.equal(after.resultCurrent, false);
  assert.ok(after.needs.filter((n) => n.tier === "model").every((n) => n.status === "open"));
  fs.rmSync(tmp, { recursive: true, force: true });
});
