#!/usr/bin/env python3
"""Score benchmark-only verification JSON for a Hydraulic_norsken agent round.

Usage: python3 score_benchmarks.py verification.json --output scorecard.json
Verdicts are preregistered as found=1, partly_found=0.5, missed=0. This intentionally
scores benchmark recall only; it is not a full claim-quality or calibration score.
"""
import argparse
import json
from pathlib import Path

SCORES = {"found": 1.0, "partly_found": 0.5, "missed": 0.0}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("verification", type=Path)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    data = json.loads(args.verification.read_text(encoding="utf-8"))
    checks = data.get("benchmark_checks", [])
    if not checks:
        raise SystemExit("verification has no benchmark_checks")
    seen = set()
    by_task_agent = {}
    for c in checks:
        task_id = c.get("task_id", data.get("task_id"))
        key = (task_id, c.get("agent_id"), c.get("benchmark_id"))
        if key in seen:
            raise SystemExit(f"duplicate benchmark check: {key}")
        seen.add(key)
        verdict = c.get("verdict")
        if verdict not in SCORES:
            raise SystemExit(f"invalid verdict {verdict!r} for {key}")
        agent = c["agent_id"]
        row = by_task_agent.setdefault((task_id, agent), {"task_id": task_id, "agent_id": agent, "found": 0, "partly_found": 0, "missed": 0, "points": 0.0, "total": 0})
        row[verdict] += 1
        row["points"] += SCORES[verdict]
        row["total"] += 1
    by_task = {}
    for row in by_task_agent.values():
        row["benchmark_recall"] = round(row["points"] / row["total"], 4) if row["total"] else None
        row["points"] = round(row["points"], 2)
        by_task.setdefault(row["task_id"], []).append(row)
    task_cards = []
    for task_id, rows in sorted(by_task.items()):
        rows.sort(key=lambda r: r["benchmark_recall"], reverse=True)
        previous, rank = None, 0
        for index, row in enumerate(rows, 1):
            if row["benchmark_recall"] != previous:
                rank = index
                previous = row["benchmark_recall"]
            row["rank_within_task"] = rank
        task_cards.append({"task_id": task_id, "scorecards": rows})
    result = {"task_ids": data.get("task_ids", [data.get("task_id")]), "verifier_id": data.get("verifier_id"), "metric": "preregistered benchmark recall only", "ranking_is_pilot_only": True, "scorecards_by_task": task_cards}
    rendered = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")


if __name__ == "__main__":
    main()
