// Independent certification of the evidence ledger (ledger/ledger.mjs, hk/contract.py) and the feedback loop.
// Run from the repository root:   node docs/certification/certify_ledger.mjs
//
// L1 Node stateVersion = Python state_version, every site (the two sides must agree on staleness)
// L2 every evidence chain re-verified with this script's own hashing
// L3 tampering in a copy: edit, delete, reorder, swap a value -> detected
// L4 a result.json changed without evidence -> check() reports it
// L5 staleness of every site's result
// L6 feedback survey writes nothing inside site folders
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const { stateVersion, readEvidence, check, derive } = await import(path.join(ROOT, "ledger", "ledger.mjs"));
const fbPath = path.join(ROOT, "ledger", "feedback.mjs");
const survey = fs.existsSync(fbPath) ? (await import(fbPath)).survey : null;

let pass = 0, fail = 0;
const report = (tag, name, ok, note = "") => { ok ? pass++ : fail++; console.log(`${ok ? "PASS" : "FAIL"}  ${tag} ${name}${note ? "  " + note : ""}`); };
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");
const sites = fs.readdirSync(path.join(ROOT, "sites")).filter((s) => fs.existsSync(path.join(ROOT, "sites", s, "site.json")));

// L1
const py = spawnSync("python3", ["-c", `
import json, os, sys
from hk import contract as c
root = sys.argv[1]
out = {s: c.state_version(os.path.join(root, "sites", s)) for s in json.loads(sys.argv[2])}
print(json.dumps(out))`, ROOT, JSON.stringify(sites)], { cwd: ROOT, encoding: "utf8" });
const pyv = JSON.parse(py.stdout.trim());
const diff = sites.filter((s) => stateVersion(path.join(ROOT, "sites", s)) !== pyv[s]);
report("L1", `Node and Python state versions agree on all ${sites.length} sites`, diff.length === 0, diff.length ? `differ: ${diff.join(", ")}` : "");

// L2: own chain verification (prev = sha256 of the previous raw line)
let chains = 0, bad = [];
for (const s of sites) {
  const p = path.join(ROOT, "sites", s, "evidence.jsonl");
  if (!fs.existsSync(p)) continue;
  chains++;
  const lines = fs.readFileSync(p).toString("utf8").split("\n").filter((l) => l.trim());
  let prev = null;
  lines.forEach((l, i) => {
    const e = JSON.parse(l);
    const exp = prev === null ? null : "sha256:" + sha(Buffer.from(prev, "utf8"));
    if ((e.prev ?? null) !== exp) bad.push(`${s}:${i + 1}`);
    prev = l;
  });
  const node = readEvidence(path.join(ROOT, "sites", s));
  if (node.errors.length) bad.push(`${s}: ledger reports ${node.errors.length} error(s)`);
}
report("L2", `${chains} evidence chains intact by independent re-hash, and the ledger agrees`, bad.length === 0, bad.slice(0, 5).join("; "));

// L3 tampering
function copySite(site) {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "hn-cert-"));
  for (const f of ["hk", "ledger", "measurement_catalogue.json", "run_block3.py", "run_block4.py"]) fs.cpSync(path.join(ROOT, f), path.join(tmp, f), { recursive: true });
  const d = path.join(tmp, "sites", site);
  fs.mkdirSync(d, { recursive: true });
  for (const f of fs.readdirSync(path.join(ROOT, "sites", site))) if (!/\.(xls|png|parquet)$/.test(f)) fs.copyFileSync(path.join(ROOT, "sites", site, f), path.join(d, f));
  return { tmp, d };
}
const tamper = {
  "edit a value in an early line": (L) => { const e = JSON.parse(L[2]); e.value = { forged: true }; L[2] = JSON.stringify(e); return L; },
  "delete a middle line": (L) => { L.splice(5, 1); return L; },
  "swap two lines": (L) => { [L[3], L[4]] = [L[4], L[3]]; return L; },
  "change only the source text of the last line": (L) => { const e = JSON.parse(L.at(-1)); e.source += " "; L[L.length - 1] = JSON.stringify(e); return L; },
};
for (const [name, fn] of Object.entries(tamper)) {
  const { tmp, d } = copySite("H716");
  const p = path.join(d, "evidence.jsonl");
  const L = fs.readFileSync(p, "utf8").split("\n").filter((l) => l.trim());
  const n0 = L.length;
  fs.writeFileSync(p, fn(L).join("\n") + "\n");
  const ev = readEvidence(d);
  if (name.includes("last line")) {
    // the newest line has no successor whose prev would expose it: a limitation of a prev-hash chain, not a pass
    console.log(`NOTE  L3 LIMITATION: ${name} -> ${ev.errors.length} chain errors. An edit of the newest line is invisible until the `
      + "next append; anchoring the head hash elsewhere (e.g. in ledger.json or git) would close this.");
  } else {
    report("L3", `tampering detected: ${name}`, ev.errors.length > 0, `${ev.errors.length} chain error(s) of ${n0} lines`);
  }
  fs.rmSync(tmp, { recursive: true, force: true });
}

// L4 result.json changed without evidence
{
  const { tmp, d } = copySite("H716");
  const rp = path.join(d, "result.json");
  const r = JSON.parse(fs.readFileSync(rp, "utf8"));
  if (r.class) {
    r.class = r.class === "suitable" ? "unsuitable" : "suitable";
    fs.writeFileSync(rp, JSON.stringify(r));
    const c = check(tmp, "H716");
    report("L4", "a class changed in result.json without evidence is reported", !c.ok, c.violations[0] ?? "");
  }
  fs.rmSync(tmp, { recursive: true, force: true });
}

// L5 staleness
const stale = [], current = [];
for (const s of sites) {
  if (!fs.existsSync(path.join(ROOT, "sites", s, "result.json"))) continue;
  (derive(ROOT, s).resultCurrent ? current : stale).push(s);
}
console.log(`NOTE  L5 results current: ${current.join(", ") || "none"}; stale (inputs, code or measurements changed since): ${stale.join(", ") || "none"}`);

// L6 survey does not write inside site folders
const snap = () => Object.fromEntries(sites.flatMap((s) => fs.readdirSync(path.join(ROOT, "sites", s)).filter((f) => !/\.(xls|parquet)$/.test(f))
  .map((f) => [`${s}/${f}`, sha(fs.readFileSync(path.join(ROOT, "sites", s, f)))])));
const before = snap();
if (survey) survey(ROOT, "reservoir_control");
const after = snap();
const changed = Object.keys({ ...before, ...after }).filter((k) => before[k] !== after[k]);
if (survey) report("L6", "feedback survey changes no file inside any site folder", changed.length === 0, changed.join(", "));
else console.log("NOTE  L6 not run: ledger/feedback.mjs is not in this repository");

console.log(`\n${pass} pass, ${fail} fail`);
process.exitCode = fail ? 1 : 0;
