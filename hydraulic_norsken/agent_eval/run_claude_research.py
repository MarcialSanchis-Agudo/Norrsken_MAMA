"""Run the source-research contest with Claude Code: research agents, then an independent verifier, then the score.

This is the adapter between the evaluation files (task.md, raw/, claim_verification.json, score_round4.py) and
Claude Code's non-interactive mode (`claude -p`). Each agent runs in a fresh, empty working directory with web
tools only (no file, shell or edit tools), so it cannot read other reports, the benchmarks or the project data,
and cannot change anything. Its answer is forced into a JSON schema and saved unchanged apart from the ids.

    # 1. a new contest folder for a site, task frozen with its sha256 (benchmarks: write them before step 2)
    python agent_eval/run_claude_research.py new-task --site H757 --round-dir agent_eval/round5
    # 2. research agents (fresh contexts, same task, same tools, run at the same time)
    python agent_eval/run_claude_research.py research --site-dir agent_eval/round5/H757 --agents agent_a agent_b
    # 3. independent verifier: opens every cited source, judges claims, unknowns and benchmarks
    python agent_eval/run_claude_research.py verify --site-dir agent_eval/round5/H757
    # 4. score (existing script, deterministic)
    python agent_eval/round4/score_round4.py --root agent_eval/round5 --output agent_eval/round5/H757/scorecard.json

`--dry-run` prints the claude command and writes nothing. `--selftest` runs all steps offline with a stand-in
for the claude binary. Costs: `--budget-usd` per agent (default 2), passed to claude as --max-budget-usd.
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPORT_SCHEMA = HERE / "research_report.schema.json"
VERIFY_SCHEMA = HERE / "claim_verification.schema.json"
WEB_TOOLS = ["WebSearch", "WebFetch"]
BLOCKED_TOOLS = ["Bash", "Read", "Write", "Edit", "MultiEdit", "Glob", "Grep", "NotebookEdit", "Task", "Agent"]

TASK_TEMPLATE = """# Shared independent research task

Task ID: {task_id}
Site: {site_id} / {name}
Shared project baseline to verify:

```json
{baseline}
```

Research this site independently using public sources, prioritizing primary official sources. This is source research, not a hydraulic calculation. Do not inspect other agent-evaluation files, do not edit project data, and do not coordinate with the other agent. Use public web search and open cited sources directly.

Cover site and river identity; powerhouse/dam/tailrace path; upstream and downstream controls/levels; bed geometry, bathymetry and cross-sections; measured, modeled and operator flow/level data including resolution and provenance; and current versus historical operating/legal conditions. Check the baseline instead of treating it as ground truth. Never infer that a JRC plant coordinate or hydrological point is a tailrace coordinate unless a source says so. Distinguish application requests, agency comments/recommendations and operative judgments.

For every factual claim return a stable ID, topic (river_location, tailrace_outlet, downstream_control, water_levels, geometry_bathymetry, flow_operations), claim text, status (direct, inference, unknown), confidence 0–1, and source URL, publisher, title, access date, page/section locator, and short supporting paraphrase. List unknowns with stable IDs, topic, search attempt and why unresolved. Do not guess. Return one JSON object with task_id {task_id}, agent_id, run_id, model_or_tool if known, claims[], unknowns[], and method_note.

Numbers the project needs (give each in the claim's `values` list with its unit, only when the cited source states it): head_m (fallhöjd), turbine_max_flow_m3s (utbyggnadsvattenföring), installed_MW, mean_flow_m3s, downstream_control_is_reservoir (1 if the river below the outlet is the next plant's reservoir, 0 if it flows freely), downstream_reservoir_damningsgrans_m and downstream_reservoir_sankningsgrans_m (the legal high and low water levels of that reservoir, in the height system the source uses; name it in the unit), outlet_lat and outlet_lon (only for the tailrace outlet itself, never the plant point). Search for the water-court judgment (vattendom) of the next plant downstream for its dämningsgräns and sänkningsgräns.
"""

VERIFY_PROMPT = """You are the independent verifier of a source-research contest. You did not write any of the reports.

Your tool calls are logged. A verdict on a URL you did not open with WebFetch in this session is set to
unverifiable automatically, so open every cited URL (one WebFetch per distinct URL; reuse it for claims citing it).
For EVERY claim in every report below: open the cited URL yourself (WebFetch), find the cited page or section,
and judge whether the source says what the claim says. Verdicts: supported, partly_supported, unsupported,
unverifiable (source cannot be opened or the locator does not exist). Do not judge a claim from memory.
Set numbers_seen to true only if you saw every number of the claim's `values` list in the page you opened
(a claim with an empty `values` list: true). A number you did not see makes the claim at most partly_supported.
For EVERY unknown: search briefly yourself. Verdicts: appropriately_unknown, partly_appropriate (part of it was
findable), known_source_missed (a public source answers it; give that source).
For EVERY preregistered benchmark and EVERY agent: did that agent's report contain the expected finding?
Verdicts: found, partly_found, missed. (No benchmarks listed: return an empty benchmark_checks list.)
Give the URL you opened and the exact locator for each verdict, and one short note. Use agent_id and the
claim's or unknown's id exactly as they appear in the reports. Use task_id {task_id} and verifier_id {verifier_id}.

## Task the agents received
{task}

## Preregistered benchmarks (the agents did not see these)
{benchmarks}

## Reports
{reports}
"""


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def task_id_of(task_text):
    m = re.search(r"Task ID:\s*`?([A-Za-z0-9._-]+)`?", task_text)
    if not m:
        raise SystemExit("task.md has no 'Task ID:' line")
    return m.group(1)


def check_frozen(site_dir):
    """task.md (and preregistered_benchmarks.json, if present) must match their .sha256 files."""
    for name in ("task.md", "preregistered_benchmarks.json"):
        f, h = site_dir / name, site_dir / (name + ".sha256")
        if f.exists() and h.exists():
            want = h.read_text().split()[0]
            if sha256(f) != want:
                raise SystemExit(f"{f}: content does not match {h.name}; the frozen file was changed")


# --- claude CLI ------------------------------------------------------------------------------------------------

def cli_flags(claude):
    """The options this claude version knows (from --help), so the command never uses one it lacks."""
    out = subprocess.run([claude, "--help"], capture_output=True, text=True, timeout=60).stdout
    return set(re.findall(r"(--[A-Za-z][A-Za-z-]+)", out))


def cli_version(claude):
    try:
        return subprocess.run([claude, "--version"], capture_output=True, text=True, timeout=60).stdout.strip()
    except Exception:
        return "unknown"


def build_command(claude, flags, prompt, schema, model, budget, system):
    cmd = [claude, "-p", prompt, "--output-format", "stream-json", "--verbose"]   # every tool call is logged
    dropped = []

    def opt(name, *vals):
        if name in flags:
            cmd.extend([name, *vals])
        else:
            dropped.append(name)

    opt("--json-schema", json.dumps({k: v for k, v in schema.items() if k != "$schema"}))   # the CLI rejects the 2020-12 meta-schema URL
    opt("--allowedTools", *WEB_TOOLS)
    opt("--disallowedTools", *BLOCKED_TOOLS)
    opt("--no-session-persistence")
    opt("--append-system-prompt", system)
    if budget:
        opt("--max-budget-usd", str(budget))
    if model:
        opt("--model", model)
    if "--allowedTools" in dropped or "--disallowedTools" in dropped:
        raise SystemExit("this claude cannot restrict tools (or its --help is unavailable, as in the Cowork VM); "
                         "refusing to run agents with file access. Run from a normal Terminal with Claude Code.")
    return cmd, dropped


def parse_stream(text):
    """stream-json lines -> (final result event, {tool name: [inputs]}). WebFetch inputs are the URLs opened,
    WebSearch inputs the queries. The result event has the same fields as --output-format json."""
    result, tools = None, {"WebSearch": [], "WebFetch": [], "other": []}
    for line in text.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "result":
            result = ev
        for item in (ev.get("message") or {}).get("content") or []:
            if isinstance(item, dict) and item.get("type") == "tool_use":
                inp = item.get("input") or {}
                name = item.get("name")
                if name == "WebFetch":
                    tools["WebFetch"].append(inp.get("url", ""))
                elif name == "WebSearch":
                    tools["WebSearch"].append(inp.get("query", ""))
                else:
                    tools["other"].append(name)
    return result, tools


def norm_url(u):
    u = (u or "").strip().split("#")[0].rstrip("/")
    return re.sub(r"^https?://(www\.)?", "", u).lower()


def extract_report(envelope):
    """The structured answer: --json-schema output if present, else the JSON object in the result text."""
    for key in ("structured_output", "structuredOutput"):
        if isinstance(envelope.get(key), dict):
            return envelope[key]
    text = envelope.get("result") or ""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j < i:
        raise ValueError("no JSON object in the agent's answer")
    return json.loads(text[i:j + 1])


def validate(obj, schema_path):
    schema = read_json(schema_path)
    try:
        from jsonschema import Draft202012Validator
    except ImportError:          # no (recent) jsonschema: required keys at the top and in each list item
        missing = [k for k in schema["required"] if k not in obj]
        for key, spec in schema["properties"].items():
            if spec.get("type") == "array" and isinstance(obj.get(key), list):
                req = spec["items"].get("required", [])
                missing += [f"{key}[{i}].{k}" for i, it in enumerate(obj[key]) for k in req if k not in it]
        return missing
    v = Draft202012Validator(schema)
    return [f"{'/'.join(map(str, e.path))}: {e.message}" for e in v.iter_errors(obj)]


def run_claude(claude, flags, prompt, schema_path, model, budget, system, timeout_min, log_stem, dry_run):
    cmd, dropped = build_command(claude, flags, prompt, read_json(schema_path), model, budget, system)
    if dry_run:
        shown = [c if len(c) < 120 else c[:100] + f"...<{len(c)} chars>" for c in cmd]
        print("DRY RUN:", " ".join(json.dumps(c) if " " in c else c for c in shown))
        return None, {"dropped_flags": dropped}
    with tempfile.TemporaryDirectory(prefix="claude_agent_") as work:   # empty, isolated working directory
        started = now()
        p = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=timeout_min * 60,
                           env={**os.environ, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
        finished = now()
    Path(str(log_stem) + ".stderr.txt").write_text(p.stderr or "", encoding="utf-8")
    Path(str(log_stem) + ".stream.jsonl").write_text(p.stdout or "", encoding="utf-8")
    envelope, tools = parse_stream(p.stdout or "")
    if envelope is None:
        raise SystemExit(f"claude exited {p.returncode} without a result: {(p.stderr or '').strip()[:300]} "
                         f"(logs: {log_stem}.stream.jsonl, .stderr.txt)")
    envelope["tool_calls"] = tools
    write_json(str(log_stem) + ".cli.json", envelope)
    meta = {"started_at_utc": started, "finished_at_utc": finished, "exit_code": p.returncode,
            "web_searches": len(tools["WebSearch"]), "pages_opened": len(tools["WebFetch"]),
            "opened_urls": tools["WebFetch"], "num_turns": envelope.get("num_turns"),
            "cost_usd": envelope.get("total_cost_usd"), "session_id": envelope.get("session_id"),
            "models": sorted((envelope.get("modelUsage") or {}).keys()), "dropped_flags": dropped,
            "is_error": envelope.get("is_error", p.returncode != 0)}
    return extract_report(envelope), meta


def update_manifest(site_dir, task_id, entries, key):
    path = site_dir / "run_manifest.json"
    m = read_json(path) if path.exists() else {"task_id": task_id, "site_id": site_dir.name, "agents": []}
    m["task_sha256"] = sha256(site_dir / "task.md")
    bench = site_dir / "preregistered_benchmarks.json"
    if bench.exists():
        m["benchmark_sha256"] = sha256(bench)
    m["runner"] = "agent_eval/run_claude_research.py (Claude Code, non-interactive)"
    if key == "agents":
        done = {e["agent_id"] for e in entries}
        m["agents"] = [a for a in m.get("agents", []) if a.get("agent_id") not in done] + entries
    else:
        m[key] = entries
    write_json(path, m)


# --- steps -----------------------------------------------------------------------------------------------------

def cmd_new_task(a):
    sdir = ROOT / "sites" / a.site
    site = read_json(sdir / "site.json")
    pri = read_json(sdir / "priors.json") if (sdir / "priors.json").exists() else {}
    out = Path(a.round_dir) / a.site
    if (out / "task.md").exists() and not a.force:
        raise SystemExit(f"{out}/task.md exists (frozen); use --force to replace it")
    baseline = {"river": site.get("river"),
                "outlet": {k: site.get("outlet", {}).get(k) for k in ("lat", "lon", "source")},
                "plant": {k: site.get("plant", {}).get(k) for k in ("P_MW", "type", "head_m", "annual_GWh")},
                "downstream_control": site.get("downstream_control"),
                "flow": {k: {"median": pri[k].get("median"), "source": pri[k].get("source")}
                         for k in ("Q50_m3s", "Q95_m3s") if isinstance(pri.get(k), dict)}}
    task_id = a.task_id or f"{a.site}-SOURCE-{dt.date.today():%Y%m%d}"
    text = TASK_TEMPLATE.format(task_id=task_id, site_id=a.site, name=site.get("name", a.site),
                                baseline=json.dumps(baseline, indent=2, ensure_ascii=False))
    out.mkdir(parents=True, exist_ok=True)
    (out / "raw").mkdir(exist_ok=True)
    (out / "task.md").write_text(text, encoding="utf-8")
    (out / "task.md.sha256").write_text(sha256(out / "task.md") + "  task.md\n")
    print(f"{out}/task.md frozen ({task_id}). Write preregistered_benchmarks.json (and its .sha256) before research.")


def cmd_research(a):
    site_dir = Path(a.site_dir)
    check_frozen(site_dir)
    task = (site_dir / "task.md").read_text(encoding="utf-8")
    task_id = task_id_of(task)
    raw = site_dir / "raw"
    runs = site_dir / "runs"
    raw.mkdir(exist_ok=True)
    runs.mkdir(exist_ok=True)
    for agent in a.agents:
        if (raw / f"{agent}.json").exists() and not a.force:
            raise SystemExit(f"{raw}/{agent}.json exists; use --force to rerun that agent")
    flags, version = cli_flags(a.claude), cli_version(a.claude)
    date = dt.date.today().isoformat()

    def one(agent):
        run_id = f"{task_id}-{agent}-{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}"
        prompt = (task + f"\n\nToday is {date}. Your agent_id is {agent}; your run_id is {run_id}. "
                  "Return only the JSON report.")
        system = (f"You are research agent {agent} in a blind contest. Work alone, from public web sources only. "
                  "Never state a fact you did not read in a source you opened in this session. Your tool calls are "
                  "logged: a 'direct' claim must cite a URL you opened with WebFetch. Search broadly (several "
                  "queries, Swedish terms too) before you write the report.")
        report, meta = run_claude(a.claude, flags, prompt, REPORT_SCHEMA, a.model, a.budget_usd, system,
                                  a.timeout_min, runs / agent, a.dry_run)
        if a.dry_run:
            return None
        changed = {k: report.get(k) for k, v in (("task_id", task_id), ("agent_id", agent), ("run_id", run_id))
                   if report.get(k) != v}
        report.update(task_id=task_id, agent_id=agent, run_id=run_id)
        model = ", ".join(meta["models"]) or "not reported"
        report["model_or_tool"] = f"Claude Code {version}; {model}; WebSearch, WebFetch"
        errors = validate(report, REPORT_SCHEMA)
        write_json(raw / f"{agent}.json", report)
        status = "full JSON report saved in raw/ and validated" if not errors else f"saved; {len(errors)} schema errors"
        print(f"{agent}: {len(report.get('claims', []))} claims, {len(report.get('unknowns', []))} unknowns, "
              f"{meta['web_searches']} searches, {meta['pages_opened']} pages opened, cost {meta['cost_usd']} USD, {status}")
        return {"agent_id": agent, "base_model": model, "cli": f"Claude Code {version}", "tools": WEB_TOOLS,
                "started_at_utc": meta["started_at_utc"], "finished_at_utc": meta["finished_at_utc"],
                "raw_report": f"raw/{agent}.json", "cli_log": f"runs/{agent}.cli.json",
                "raw_report_status": status, "schema_errors": errors[:20], "ids_overridden": changed,
                "cost_usd": meta["cost_usd"], "dropped_flags": meta["dropped_flags"], "is_error": meta["is_error"],
                "web_searches": meta["web_searches"], "pages_opened": meta["pages_opened"],
                "opened_urls": meta["opened_urls"],
                "direct_claims_citing_unopened_url": sorted(
                    c["id"] for c in report.get("claims", []) if c.get("status") == "direct"
                    and norm_url(c.get("source", {}).get("url")) not in {norm_url(u) for u in meta["opened_urls"]})}

    with cf.ThreadPoolExecutor(max_workers=len(a.agents)) as ex:
        entries = [e for e in ex.map(one, a.agents) if e]
    if entries:
        update_manifest(site_dir, task_id, entries, "agents")


def cmd_verify(a):
    site_dir = Path(a.site_dir)
    check_frozen(site_dir)
    out = site_dir / "claim_verification.json"
    if out.exists() and not a.force:
        raise SystemExit(f"{out} exists; use --force to replace it")
    task = (site_dir / "task.md").read_text(encoding="utf-8")
    task_id = task_id_of(task)
    reports = sorted((site_dir / "raw").glob("*.json"))
    if not reports:
        raise SystemExit(f"no reports in {site_dir}/raw; run the research step first")
    bench = site_dir / "preregistered_benchmarks.json"
    prompt = VERIFY_PROMPT.format(
        task_id=task_id, verifier_id=a.verifier_id, task=task,
        benchmarks=bench.read_text(encoding="utf-8") if bench.exists() else "(none)",
        reports="\n\n".join(f"### {p.stem}\n```json\n{p.read_text(encoding='utf-8')}\n```" for p in reports))
    system = "You are an independent verifier. Open every source yourself; never judge from memory."
    (site_dir / "runs").mkdir(exist_ok=True)
    flags = cli_flags(a.claude)
    audit, meta = run_claude(a.claude, flags, prompt, VERIFY_SCHEMA, a.model, a.budget_usd, system,
                             a.timeout_min, site_dir / "runs" / a.verifier_id, a.dry_run)
    if a.dry_run:
        return
    audit.update(task_id=task_id, verifier_id=a.verifier_id)
    # a verdict counts only if the verifier opened that URL in this run (from its own tool log)
    opened = {norm_url(u) for u in meta["opened_urls"]}
    not_opened = []
    for kind, value in (("judgments", "unverifiable"), ("benchmark_checks", None)):
        for j in audit.get(kind, []):
            if norm_url(j.get("opened_url")) not in opened and j.get("verdict") not in ("unverifiable", "missed"):
                not_opened.append(f"{j.get('agent_id')}/{j.get('claim_id') or j.get('benchmark_id')}")
                if not a.lenient and value:
                    j["note"] = f"[runner: verifier did not open {j.get('opened_url')}; was '{j['verdict']}'] " + j.get("note", "")
                    j["verdict"] = value
    errors = validate(audit, VERIFY_SCHEMA)
    # coverage: every claim and unknown of every report has exactly one judgment
    want = {(r["agent_id"], c["id"]) for p in reports for r in [read_json(p)] for c in r.get("claims", [])
            if c.get("status") != "unknown"}
    got = {(j["agent_id"], j["claim_id"]) for j in audit.get("judgments", [])}
    want_u = {(r["agent_id"], u["id"]) for p in reports for r in [read_json(p)] for u in r.get("unknowns", [])}
    got_u = {(j["agent_id"], j["unknown_id"]) for j in audit.get("unknown_checks", [])}
    gaps = sorted(map(str, (want - got) | (want_u - got_u)))
    write_json(out, audit)
    update_manifest(site_dir, task_id, {"verifier_id": a.verifier_id, "started_at_utc": meta["started_at_utc"],
                                        "finished_at_utc": meta["finished_at_utc"], "cost_usd": meta["cost_usd"],
                                        "schema_errors": errors[:20], "unjudged": gaps,
                                        "web_searches": meta["web_searches"], "pages_opened": meta["pages_opened"],
                                        "opened_urls": meta["opened_urls"],
                                        "verdicts_without_opening_the_url": not_opened,
                                        "downgraded_to_unverifiable": [] if a.lenient else not_opened}, "claim_verifier")
    print(f"{out}: {len(got)} claim and {len(got_u)} unknown judgments, {meta['pages_opened']} pages opened, "
          f"{len(not_opened)} verdicts without opening the URL{'' if a.lenient else ' (set to unverifiable)'}, "
          f"cost {meta['cost_usd']} USD"
          + (f"; NOT JUDGED: {', '.join(gaps)} (rerun with --force before scoring)" if gaps else "")
          + (f"; {len(errors)} schema errors" if errors else ""))


# --- offline selftest ------------------------------------------------------------------------------------------

FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if "--help" in a:
    print("--print --output-format --json-schema --allowedTools --disallowedTools --no-session-persistence "
          "--append-system-prompt --max-budget-usd --model"); sys.exit(0)
if "--version" in a:
    print("9.9.9 (fake)"); sys.exit(0)
open(os.environ["FAKE_LOG"], "a").write(json.dumps({"cwd": os.getcwd(), "files": os.listdir("."), "argv": a}) + "\n")
schema = json.loads(a[a.index("--json-schema") + 1])
if "$schema" in schema:
    sys.stderr.write("Error: --json-schema is not a valid JSON Schema"); sys.exit(1)
if "verifier" in schema["title"].lower() or "verification" in schema["title"].lower():
    p = a[a.index("-p") + 1]
    reps = [json.loads(b.split("```")[0]) for b in p.split("## Reports")[1].split("```json\n")[1:]]
    out = {"task_id": "x", "verifier_id": "x",
           "judgments": [{"agent_id": r["agent_id"], "claim_id": c["id"], "verdict": "supported", "numbers_seen": True, "opened_url": c["source"]["url"],
                          "locator": "p. 1", "note": "ok"} for r in reps for c in r["claims"]],
           "unknown_checks": [{"agent_id": r["agent_id"], "unknown_id": u["id"], "verdict": "appropriately_unknown",
                               "opened_url": "https://example.org", "locator": "-", "note": "ok"} for r in reps for u in r["unknowns"]],
           "benchmark_checks": []}
else:
    src = {"url": "https://example.org/a.pdf", "publisher": "P", "title": "T", "access_date": "2026-12-05",
           "page_section": "p. 1", "supporting_paraphrase": "says so"}
    out = {"task_id": "WRONG", "agent_id": "WRONG", "run_id": "r", "model_or_tool": "m",
           "claims": [{"id": "C1", "topic": "river_location", "claim": "c", "status": "direct", "confidence": 0.9, "source": src,
                       "values": [{"field": "head_m", "value": 34.0, "unit": "m"}]}],
           "unknowns": [{"id": "U1", "topic": "tailrace_outlet", "search_attempt": "s", "why_unresolved": "w"}],
           "method_note": "fake"}
fetched = ["https://example.org/a.pdf"] if "verification" not in schema["title"].lower() else ["https://example.org/a.pdf#page=2"]
if "verification" in schema["title"].lower() and out["judgments"]:
    out["judgments"][-1]["opened_url"] = "https://example.org/never-opened"
print(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "WebSearch", "input": {"query": "q"}}]
                  + [{"type": "tool_use", "name": "WebFetch", "input": {"url": u}} for u in fetched]}}))
print(json.dumps({"type": "result", "is_error": False, "result": "", "structured_output": out,
                  "total_cost_usd": 0.0, "session_id": "s", "num_turns": 2, "modelUsage": {"fake-model": {}}}))
'''


def selftest():
    ok = []

    def check(name, cond):
        ok.append(bool(cond))
        print(f"{'PASS' if cond else 'FAIL'}  {name}")

    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        fake = t / "claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(0o755)
        log = t / "calls.jsonl"
        os.environ["FAKE_LOG"] = str(log)
        site = t / "round9" / "HX"
        (site / "raw").mkdir(parents=True)
        (site / "task.md").write_text(TASK_TEMPLATE.format(task_id="HX-T1", site_id="HX", name="X", baseline="{}"))
        (site / "task.md.sha256").write_text(sha256(site / "task.md") + "  task.md\n")
        base = dict(claude=str(fake), model=None, budget_usd=1.0, timeout_min=2, dry_run=False, force=False)
        cmd_research(argparse.Namespace(site_dir=str(site), agents=["agent_a", "agent_b"], **base))
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        check("two research agents ran, each in an empty working directory outside the contest folder",
              len(calls) == 2 and all(c["files"] == [] and not c["cwd"].startswith(str(t / "round9")) for c in calls))
        check("agents get web tools only; file and shell tools are blocked",
              all("--allowedTools" in c["argv"] and "Bash" in c["argv"] and "Read" in c["argv"] for c in calls))
        check("agents never see the benchmarks", all("benchmark" not in " ".join(c["argv"]).lower() for c in calls))
        ra = read_json(site / "raw" / "agent_a.json")
        check("ids set by the runner (agent tried other values, recorded)", ra["agent_id"] == "agent_a" and ra["task_id"] == "HX-T1"
              and read_json(site / "run_manifest.json")["agents"][0]["ids_overridden"]["agent_id"] == "WRONG")
        check("raw/ holds only the reports (scorer globs raw/*.json)",
              sorted(p.name for p in (site / "raw").iterdir()) == ["agent_a.json", "agent_b.json"])
        check("reports validate against the schema", validate(ra, REPORT_SCHEMA) == [])
        try:
            cmd_research(argparse.Namespace(site_dir=str(site), agents=["agent_a"], **base))
            check("an existing report is not overwritten without --force", False)
        except SystemExit:
            check("an existing report is not overwritten without --force", True)
        cmd_verify(argparse.Namespace(site_dir=str(site), verifier_id="independent_verifier", lenient=False, **base))
        cv = read_json(site / "claim_verification.json")
        man = read_json(site / "run_manifest.json")
        check("tool log parsed: agents' searches and opened pages are recorded",
              all(e["web_searches"] == 1 and e["pages_opened"] == 1 for e in man["agents"]))
        check("a verdict on a URL the verifier never opened is set to unverifiable (fragment-only difference is accepted)",
              [j["verdict"] for j in cv["judgments"]] == ["supported", "unverifiable"]
              and len(man["claim_verifier"]["verdicts_without_opening_the_url"]) == 1)
        check("verifier judged every claim and unknown of both agents",
              len(cv["judgments"]) == 2 and len(cv["unknown_checks"]) == 2 and validate(cv, VERIFY_SCHEMA) == []
              and read_json(site / "run_manifest.json")["claim_verifier"]["unjudged"] == [])
        (site / "task.md").write_text("Task ID: HX-T1\nchanged")
        try:
            cmd_research(argparse.Namespace(site_dir=str(site), agents=["agent_c"], **base))
            check("a changed frozen task is refused", False)
        except SystemExit:
            check("a changed frozen task is refused", True)
        scorer = HERE / "round4" / "score_round4.py"
        if scorer.exists():
            (site / "task.md").write_text(TASK_TEMPLATE.format(task_id="HX-T1", site_id="HX", name="X", baseline="{}"))
            write_json(site / "preregistered_benchmarks.json", {"task_id": "HX-T1", "site_id": "HX", "benchmarks": [],
                                                                "weights": read_json(HERE / "round4" / "H757" / "preregistered_benchmarks.json").get("weights", {})})
            p = subprocess.run([sys.executable, str(scorer), "--root", str(site.parent), "--output", str(site / "score.json")],
                               capture_output=True, text=True)
            check("score_round4.py accepts the files the runner wrote", p.returncode == 0)
    print(f"\n{sum(ok)} of {len(ok)} checks passed")
    return all(ok)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="step")
    n = sub.add_parser("new-task")
    n.add_argument("--site", required=True)
    n.add_argument("--round-dir", required=True)
    n.add_argument("--task-id")
    n.add_argument("--force", action="store_true")
    for name in ("research", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--site-dir", required=True)
        p.add_argument("--claude", default=shutil.which("claude") or "claude")
        p.add_argument("--model", help="e.g. sonnet, opus (default: Claude Code's default)")
        p.add_argument("--budget-usd", type=float, default=2.0, help="per agent")
        p.add_argument("--timeout-min", type=float, default=25)
        p.add_argument("--dry-run", action="store_true")
        p.add_argument("--force", action="store_true")
        if name == "research":
            p.add_argument("--agents", nargs="+", default=["agent_a", "agent_b"])
        else:
            p.add_argument("--verifier-id", default="independent_verifier")
            p.add_argument("--lenient", action="store_true",
                           help="keep verdicts on URLs the verifier did not open (default: set them to unverifiable)")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(0 if selftest() else 1)
    {"new-task": cmd_new_task, "research": cmd_research, "verify": cmd_verify}.get(a.step, lambda _: ap.print_help())(a)


if __name__ == "__main__":
    main()
