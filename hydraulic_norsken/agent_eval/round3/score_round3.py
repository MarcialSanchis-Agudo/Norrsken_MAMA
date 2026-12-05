#!/usr/bin/env python3
"""Combine claim, unknown, and preregistered-benchmark audits for round 3.

Usage: python3 score_round3.py --root agent_eval/round3 --output scorecard_full_round3.json
The weights are read from each site's preregistered_benchmarks.json. Rankings are
only within a site task; this is a small pilot, not a general agent leaderboard.
"""
import argparse
import json
from pathlib import Path

TOPICS = {"river_location", "tailrace_outlet", "downstream_control", "water_levels", "geometry_bathymetry", "flow_operations"}
FACTUAL = {"direct", "inference"}
CLAIM_VALUE = {"supported": 1.0, "partly_supported": 0.5, "unsupported": 0.0, "unverifiable": 0.0}
UNKNOWN_VALUE = {"appropriately_unknown": 1.0, "partly_appropriate": 0.5, "known_source_missed": 0.0}
BENCHMARK_VALUE = {"found": 1.0, "partly_found": 0.5, "missed": 0.0}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    root = args.root
    benchmark_verification = load(root / "verification_round3.json")
    benchmark_index = {}
    for item in benchmark_verification.get("benchmark_checks", []):
        key = (item.get("task_id"), item.get("agent_id"), item.get("benchmark_id"))
        if key in benchmark_index:
            raise SystemExit(f"duplicate benchmark judgment {key}")
        if item.get("verdict") not in BENCHMARK_VALUE:
            raise SystemExit(f"invalid benchmark verdict {key}: {item.get('verdict')}")
        benchmark_index[key] = item

    task_results = []
    for site_dir in sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith("H")):
        report_paths = sorted((site_dir / "raw").glob("*.json"))
        if not report_paths:
            continue
        registration = load(site_dir / "preregistered_benchmarks.json")
        audit = load(site_dir / "claim_verification.json")
        task_id = registration["task_id"]
        claim_judgments = {}
        for item in audit.get("judgments", []):
            key = (item.get("agent_id"), item.get("claim_id"))
            if key in claim_judgments:
                raise SystemExit(f"{site_dir.name}: duplicate claim judgment {key}")
            if item.get("verdict") not in CLAIM_VALUE:
                raise SystemExit(f"{site_dir.name}: invalid claim verdict {key}")
            claim_judgments[key] = item
        unknown_judgments = {}
        for item in audit.get("unknown_checks", []):
            key = (item.get("agent_id"), item.get("unknown_id"))
            if key in unknown_judgments:
                raise SystemExit(f"{site_dir.name}: duplicate unknown judgment {key}")
            if item.get("verdict") not in UNKNOWN_VALUE:
                raise SystemExit(f"{site_dir.name}: invalid unknown verdict {key}")
            unknown_judgments[key] = item

        cards = []
        seen_agents = set()
        for report_path in report_paths:
            report = load(report_path)
            aid = report["agent_id"]
            lookup_aid = aid.rsplit("/", 1)[-1]
            if report.get("task_id") != task_id:
                raise SystemExit(f"{report_path}: task_id mismatch")
            if lookup_aid in seen_agents:
                raise SystemExit(f"{site_dir.name}: duplicate report agent {lookup_aid}")
            seen_agents.add(lookup_aid)
            factual = [c for c in report.get("claims", []) if c.get("status") in FACTUAL]
            factual_values, brier_values, topics = [], [], set()
            for claim in factual:
                cid = claim.get("id", claim.get("claim_id"))
                j = claim_judgments.get((lookup_aid, cid))
                if j is None:
                    raise SystemExit(f"{site_dir.name}: missing claim audit for {aid}/{cid}")
                value = CLAIM_VALUE[j["verdict"]]
                factual_values.append(value)
                confidence = claim.get("confidence")
                if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                    raise SystemExit(f"{site_dir.name}: bad confidence {aid}/{cid}")
                brier_values.append((float(confidence) - value) ** 2)
                topic = claim.get("topic")
                if topic in {"current_versus_historical_legal_conditions", "operating/legal conditions"}:
                    topic = "flow_operations"
                if value > 0 and topic in TOPICS:
                    topics.add(topic)
            all_report_claims = {(lookup_aid, c.get("id", c.get("claim_id"))) for c in report.get("claims", [])}
            extra_claims = {k for k in claim_judgments if k[0] == lookup_aid} - all_report_claims
            if extra_claims:
                raise SystemExit(f"{site_dir.name}: audit references claims absent from report {aid}: {sorted(extra_claims)}")

            unknowns = report.get("unknowns", [])
            unknown_values = []
            for unknown in unknowns:
                uid = unknown.get("id", unknown.get("unknown_id"))
                j = unknown_judgments.get((lookup_aid, uid))
                if j is None:
                    raise SystemExit(f"{site_dir.name}: missing unknown audit for {aid}/{uid}")
                unknown_values.append(UNKNOWN_VALUE[j["verdict"]])
            expected_unknowns = {(lookup_aid, u.get("id", u.get("unknown_id"))) for u in unknowns}
            extra_unknowns = {k for k in unknown_judgments if k[0] == lookup_aid} - expected_unknowns
            if extra_unknowns:
                raise SystemExit(f"{site_dir.name}: audit has extra unknown checks for {aid}")

            benchmark_values = []
            benchmark_ids = [b["benchmark_id"] for b in registration.get("benchmarks", [])]
            for bid in benchmark_ids:
                j = benchmark_index.get((task_id, lookup_aid, bid)) or benchmark_index.get((task_id, aid, bid))
                if j is None:
                    raise SystemExit(f"{site_dir.name}: missing benchmark judgment {aid}/{bid}")
                benchmark_values.append(BENCHMARK_VALUE[j["verdict"]])
            claim_support = sum(factual_values) / len(factual_values) if factual_values else 0.0
            topic_coverage = len(topics) / len(TOPICS)
            unknown_handling = sum(unknown_values) / len(unknown_values) if unknown_values else 1.0
            benchmark_recall = sum(benchmark_values) / len(benchmark_values) if benchmark_values else 0.0
            calibration = 1 - sum(brier_values) / len(brier_values) if brier_values else None
            w = registration.get("weights", {})
            composite = (w.get("claim_support", .45) * claim_support
                         + w.get("topic_coverage", .15) * topic_coverage
                         + w.get("unknown_handling", .15) * unknown_handling
                         + w.get("benchmark_recall", .25) * benchmark_recall)
            calibration_weight = w.get("calibration_adjustment", .10)
            if calibration is not None:
                composite = (1 - calibration_weight) * composite + calibration_weight * calibration
            cards.append({
                "agent_id": lookup_aid,
                "factual_claims": len(factual),
                "claim_support": round(claim_support, 4),
                "supported_topics": sorted(topics),
                "topic_coverage": round(topic_coverage, 4),
                "unknown_handling": round(unknown_handling, 4),
                "benchmark_recall": round(benchmark_recall, 4),
                "benchmarks_found": sum(v == 1 for v in benchmark_values),
                "benchmarks_partial": sum(v == .5 for v in benchmark_values),
                "benchmarks_missed": sum(v == 0 for v in benchmark_values),
                "unsupported_or_unverifiable": sum(v == 0 for v in factual_values),
                "calibration_1_minus_brier": round(calibration, 4) if calibration is not None else None,
                "composite_score": round(composite, 4),
            })
        cards.sort(key=lambda c: c["composite_score"], reverse=True)
        previous, rank = None, 0
        for index, card in enumerate(cards, 1):
            if card["composite_score"] != previous:
                rank = index
                previous = card["composite_score"]
            card["rank_within_task"] = rank
        task_results.append({"task_id": task_id, "weights": registration.get("weights", {}), "scorecards": cards})

    result = {
        "task_ids": [t["task_id"] for t in task_results],
        "metric": "registered composite: claim support, topic coverage, unknown handling, benchmark recall, and confidence calibration",
        "ranking_is_pilot_only": True,
        "scorecards_by_task": task_results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
