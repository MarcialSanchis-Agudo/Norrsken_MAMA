"""Step 18: bring verified findings of the research agents into a site's evidence log, and from there into the twin.

Reads one contest folder (task.md, raw/<agent>.json, claim_verification.json, written by
agent_eval/run_claude_research.py). A claim counts only if its status is "direct", the independent verifier
judged it "supported" (with --accept-partial also "partly_supported"), and the verifier saw its numbers in the
page it opened (numbers_seen). Its numbers are logged as evidence
`finding.<field>` (kind observation, with agent, claim, URL and verdict), so `node ledger/ledger.mjs status`
and the evidence log show where each value came from. Disagreeing numbers are kept side by side and flagged.

Two findings are twin inputs and are logged as one measurement, `measure.document_research`, which
12_hydraulic_twin.py applies as a Bayesian update on its next run:
- downstream_control_is_reservoir  -> reservoir_control (value 0 or 1, sd 0.05)
- the downstream reservoir's legal range R = dämningsgräns - sänkningsgräns, both from one claim ->
  pool_drop_low_m with mean R/2 and sd R/sqrt(12) (a uniform level within the legal range; the actual
  operating level needs a level logger). Ranges outside 0 to 20 m are refused.

    python 18_agent_findings.py --contest agent_eval/round6/H326 --site H326
    node ledger/ledger.mjs run --site H326
"""
import argparse
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from hk import contract as c  # noqa: E402

BY = "18_agent_findings"
MEASUREMENT = "measure.document_research"
AGREE_REL = 0.02


def read_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def accepted_findings(contest, accept_partial=False):
    """{field: [ {value, unit, agent_id, claim_id, url, verdict} ]} from claims the verifier supported."""
    audit = read_json(contest / "claim_verification.json")
    ok = {"supported", "partly_supported"} if accept_partial else {"supported"}
    verdict = {(j["agent_id"], j["claim_id"]): j["verdict"] for j in audit.get("judgments", [])}
    # a number counts only if the verifier saw it in the page (older audits without the field: not seen)
    seen = {(j["agent_id"], j["claim_id"]): j.get("numbers_seen") is True for j in audit.get("judgments", [])}
    out, skipped = {}, 0
    for p in sorted((contest / "raw").glob("*.json")):
        r = read_json(p)
        for cl in r.get("claims", []):
            v = verdict.get((r["agent_id"], cl["id"]))
            vals = cl.get("values") or []
            if cl.get("status") != "direct" or v not in ok or (vals and not seen.get((r["agent_id"], cl["id"]))):
                skipped += len(vals)
                continue
            for x in vals:
                out.setdefault(x["field"], []).append({"value": float(x["value"]), "unit": x.get("unit", ""),
                                                      "agent_id": r["agent_id"], "claim_id": cl["id"],
                                                      "url": cl["source"]["url"], "verdict": v})
    return out, skipped, audit.get("verifier_id", "verifier")


def agree(vals):
    a = [v["value"] for v in vals]
    m = sum(a) / len(a)
    return all(abs(x - m) <= AGREE_REL * max(abs(m), 1e-9) for x in a)


def twin_inputs(found):
    """Measurement values for the twin, with the reason for each."""
    out, why = {}, []
    ctl = found.get("downstream_control_is_reservoir", [])
    if ctl and agree(ctl) and ctl[0]["value"] in (0.0, 1.0):
        out["reservoir_control"] = {"value": ctl[0]["value"], "sd": 0.05}
        why.append(f"reservoir_control = {ctl[0]['value']:.0f} from {', '.join(v['agent_id'] + '/' + v['claim_id'] for v in ctl)}")
    elif ctl:
        why.append("downstream control: agents disagree, not applied")
    hi = {(v["agent_id"], v["claim_id"]): v for v in found.get("downstream_reservoir_damningsgrans_m", [])}
    lo = {(v["agent_id"], v["claim_id"]): v for v in found.get("downstream_reservoir_sankningsgrans_m", [])}
    ranges = [(k, hi[k]["value"] - lo[k]["value"]) for k in sorted(set(hi) & set(lo))]
    good = [(k, r) for k, r in ranges if 0.0 < r <= 20.0]
    if good:
        rs = [r for _, r in good]
        if max(rs) - min(rs) <= 0.1:
            R = sum(rs) / len(rs)
            out["pool_drop_low_m"] = {"value": round(R / 2, 3), "sd": round(R / math.sqrt(12), 3)}
            why.append(f"pool_drop_low_m ~ uniform(0, {R:.2f} m) legal range from {', '.join(a + '/' + b for (a, b), _ in good)}")
        else:
            why.append(f"legal ranges disagree ({', '.join(f'{r:.2f}' for r in rs)} m), not applied")
    elif ranges:
        why.append(f"legal range outside 0-20 m ({', '.join(f'{r:.2f}' for _, r in ranges)}), not applied")
    elif hi or lo:
        why.append("only one of dämningsgräns / sänkningsgräns found in one claim, not applied")
    return out, why


def already_imported(sdir, task_id):
    path = Path(sdir) / "evidence.jsonl"
    if not path.exists():
        return False
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("by") == BY and task_id in str(e.get("source", "")):
            return True
    return False


def logged_fields(sdir, task_id):
    """finding.<field> needs this script logged earlier for this task, with their latest value."""
    path, latest = Path(sdir) / "evidence.jsonl", {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("by") == BY and task_id in str(e.get("source", "")) and str(e.get("need", "")).startswith("finding."):
                latest[e["need"][len("finding."):]] = e.get("value")
    return {f for f, v in latest.items() if not (isinstance(v, dict) and v.get("withdrawn"))}


def run(contest, sdir, accept_partial=False, force=False):
    contest, sdir = Path(contest), Path(sdir)
    task = (contest / "task.md").read_text(encoding="utf-8")
    task_id = next(l.split(":", 1)[1].strip().strip("`") for l in task.splitlines() if l.startswith("Task ID:"))
    if already_imported(sdir, task_id) and not force:
        print(f"{sdir.name}: findings of {task_id} already in the evidence log (use --force to add them again)")
        return None
    found, skipped, verifier = accepted_findings(contest, accept_partial)
    src = f"agent research {task_id} ({contest.as_posix()}), claims judged '{'supported or partly_supported' if accept_partial else 'supported'}' by {verifier}"
    for field in sorted(found):
        vals = found[field]
        c.append_evidence(str(sdir), f"finding.{field}",
                          {"values": vals, "agree": agree(vals), "unit": vals[0]["unit"]},
                          "observation", src, BY)
        flag = "" if agree(vals) else "  DISAGREE"
        listed = ", ".join("%g %s (%s/%s)" % (v["value"], v["unit"], v["agent_id"], v["claim_id"]) for v in vals)
        print(f"  finding.{field:40s} {listed}{flag}")
    for field in sorted(logged_fields(sdir, task_id) - set(found)):   # the evidence log is append-only: withdraw
        c.append_evidence(str(sdir), f"finding.{field}", {"values": [], "withdrawn": True}, "observation",
                          src + "; no longer accepted under the current rule", BY)
        print(f"  finding.{field:40s} WITHDRAWN (no longer accepted)")
    inputs, why = twin_inputs(found)
    for w in why:
        print("  twin:", w)
    if inputs:
        c.append_evidence(str(sdir), MEASUREMENT, inputs, "observation", src + "; " + "; ".join(why), BY)
        print(f"{sdir.name}: {MEASUREMENT} logged; run `node ledger/ledger.mjs run --site {sdir.name}` to update the class")
    else:
        print(f"{sdir.name}: no finding maps to a twin input; the class does not change")
    print(f"  ({skipped} numbers skipped: claim not direct, not supported, or number not seen by the verifier)")
    return found, inputs


def selftest():
    import tempfile
    rows = []

    def check(name, cond):
        rows.append(bool(cond))
        print(f"{'PASS' if cond else 'FAIL'}  {name}")

    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        contest, sdir = t / "contest", t / "site"
        (contest / "raw").mkdir(parents=True)
        sdir.mkdir()
        (contest / "task.md").write_text("Task ID: HX-T9\n")
        src = {"url": "https://example.org/dom.pdf", "publisher": "", "title": "", "access_date": "", "page_section": "", "supporting_paraphrase": ""}

        def claim(i, status, values):
            return {"id": i, "topic": "water_levels", "claim": "x", "status": status, "confidence": 0.8, "source": src, "values": values}
        a = {"agent_id": "agent_a", "claims": [
            claim("C1", "direct", [{"field": "downstream_reservoir_damningsgrans_m", "value": 52.3, "unit": "m RH00"},
                                   {"field": "downstream_reservoir_sankningsgrans_m", "value": 51.1, "unit": "m RH00"}]),
            claim("C2", "direct", [{"field": "downstream_control_is_reservoir", "value": 1, "unit": "-"}]),
            claim("C3", "direct", [{"field": "head_m", "value": 34, "unit": "m"}]),
            claim("C4", "inference", [{"field": "turbine_max_flow_m3s", "value": 999, "unit": "m3/s"}])]}
        b = {"agent_id": "agent_b", "claims": [
            claim("C1", "direct", [{"field": "head_m", "value": 31.0, "unit": "m"}]),
            claim("C2", "direct", [{"field": "installed_MW", "value": 152, "unit": "MW"}])]}
        for r in (a, b):
            (contest / "raw" / f"{r['agent_id']}.json").write_text(json.dumps(r))
        js = [{"agent_id": "agent_a", "claim_id": k, "verdict": "supported", "numbers_seen": True} for k in ("C1", "C2", "C3", "C4")]
        js += [{"agent_id": "agent_b", "claim_id": "C1", "verdict": "supported", "numbers_seen": True},
               {"agent_id": "agent_b", "claim_id": "C2", "verdict": "unsupported", "numbers_seen": True},
               {"agent_id": "agent_b", "claim_id": "C3", "verdict": "supported", "numbers_seen": False}]
        b["claims"].append(claim("C3", "direct", [{"field": "mean_flow_m3s", "value": 320, "unit": "m3/s"}]))
        (contest / "raw" / "agent_b.json").write_text(json.dumps(b))
        (contest / "claim_verification.json").write_text(json.dumps({"verifier_id": "v", "judgments": js}))
        found, inputs = run(contest, sdir)
        check("inference claims, claims the verifier did not support, and numbers it did not see are ignored",
              "turbine_max_flow_m3s" not in found and "installed_MW" not in found and "mean_flow_m3s" not in found)
        check("disagreeing values are kept side by side and flagged", len(found["head_m"]) == 2 and not agree(found["head_m"]))
        check("legal range 1.2 m -> pool_drop_low_m mean 0.6, sd 1.2/sqrt(12)",
              abs(inputs["pool_drop_low_m"]["value"] - 0.6) < 1e-9 and abs(inputs["pool_drop_low_m"]["sd"] - 0.346) < 1e-3)
        check("downstream reservoir -> reservoir_control 1", inputs["reservoir_control"] == {"value": 1.0, "sd": 0.05})
        obs = c.observations(str(sdir))
        check("the twin reads them as observations", sorted(o["input"] for o in obs) == ["pool_drop_low_m", "reservoir_control"])
        check("importing the same contest twice adds nothing", run(contest, sdir) is None)
        audit = json.loads((contest / "claim_verification.json").read_text())
        for j in audit["judgments"]:
            if j["claim_id"] == "C3" and j["agent_id"] == "agent_a":
                j["numbers_seen"] = False
        (contest / "claim_verification.json").write_text(json.dumps(audit))
        run(contest, sdir, force=True)
        last = [json.loads(l) for l in (sdir / "evidence.jsonl").read_text().splitlines() if '"finding.head_m"' in l][-1]
        check("a re-import replaces a finding with the values still accepted (head_m: agent_b only)",
              [v["agent_id"] for v in last["value"]["values"]] == ["agent_b"])
        for j in audit["judgments"]:
            if j["claim_id"] == "C1" and j["agent_id"] == "agent_b":
                j["numbers_seen"] = False
        (contest / "claim_verification.json").write_text(json.dumps(audit))
        run(contest, sdir, force=True)
        last = [json.loads(l) for l in (sdir / "evidence.jsonl").read_text().splitlines() if '"finding.head_m"' in l][-1]
        check("a re-import withdraws a finding no value supports any more", last["value"].get("withdrawn") is True)
    print(f"\n{sum(rows)} of {len(rows)} checks passed")
    return all(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--contest", help="contest folder, e.g. agent_eval/round6/H326")
    ap.add_argument("--site")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--accept-partial", action="store_true", help="also use claims judged partly_supported")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(0 if selftest() else 1)
    if not (a.contest and a.site):
        ap.error("--contest and --site are required")
    run(a.contest, os.path.join(a.root, "sites", a.site), a.accept_partial, a.force)


if __name__ == "__main__":
    main()
