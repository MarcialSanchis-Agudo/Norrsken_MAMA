#!/usr/bin/env python3
"""Score reports against independent claim judgments, unknown checks and benchmarks."""
import argparse
import json
from pathlib import Path

TASK = "H737-SOURCE-COMP-002"
TOPICS = {
    "river_location", "tailrace_outlet", "downstream_control",
    "water_levels", "geometry_bathymetry", "flow_operations",
}
VERDICT = {"supported": 1.0, "partly_supported": 0.5,
           "unsupported": 0.0, "unverifiable": 0.0}
BENCHMARK = {"found": 1.0, "partly_found": 0.5, "missed": 0.0}
UNKNOWN = {"appropriately_unknown": 1.0, "partly_appropriate": 0.5,
           "known_source_missed": 0.0}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def unique_index(items, key_fields, label, errors):
    indexed = {}
    for item in items:
        key = tuple(item.get(k) for k in key_fields)
        if key in indexed:
            errors.append(f"duplicate {label}: {key}")
        indexed[key] = item
    return indexed


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--reports", nargs="+", required=True, type=Path)
    ap.add_argument("--verification", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args()
    reports = [load(p) for p in args.reports]
    verification = load(args.verification)
    errors = []

    report_agents = [r.get("agent_id") for r in reports]
    if len(set(report_agents)) != len(report_agents):
        errors.append("agent_id values must be unique")
    for path, report in zip(args.reports, reports):
        if report.get("task_id") != TASK:
            errors.append(f"{path}: wrong task_id")
        for field in ("agent_id", "run_id", "claims", "unknowns"):
            if field not in report:
                errors.append(f"{path}: missing {field}")
        claim_ids, unknown_ids = set(), set()
        for claim in report.get("claims", []):
            cid = claim.get("claim_id")
            if not cid or cid in claim_ids:
                errors.append(f"{path}: missing or duplicate claim_id {cid!r}")
            claim_ids.add(cid)
            if claim.get("topic") not in TOPICS:
                errors.append(f"{path}: invalid topic on {cid}")
            if claim.get("status") not in ("direct", "inference", "unknown"):
                errors.append(f"{path}: invalid status on {cid}")
            confidence = claim.get("confidence")
            if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                errors.append(f"{path}: invalid confidence on {cid}")
            if claim.get("status") in ("direct", "inference"):
                evidence = claim.get("evidence", [])
                if not evidence:
                    errors.append(f"{path}: factual claim {cid} has no evidence")
                for ev in evidence:
                    for field in ("url", "publisher", "title", "accessed_at_utc", "locator", "support_paraphrase"):
                        if not ev.get(field):
                            errors.append(f"{path}: {cid} evidence missing {field}")
        for unknown in report.get("unknowns", []):
            uid = unknown.get("unknown_id")
            if not uid or uid in unknown_ids:
                errors.append(f"{path}: missing or duplicate unknown_id {uid!r}")
            unknown_ids.add(uid)
            for field in ("topic", "question", "search_attempt", "why_unresolved"):
                if not unknown.get(field):
                    errors.append(f"{path}: unknown {uid} missing {field}")

    if verification.get("task_id") != TASK:
        errors.append("verification file has wrong task_id")
    if errors:
        raise SystemExit("\n".join(errors))

    judgments = unique_index(verification.get("judgments", []),
                             ("agent_id", "claim_id"), "claim judgment", errors)
    unknown_checks = unique_index(verification.get("unknown_checks", []),
                                  ("agent_id", "unknown_id"), "unknown check", errors)
    benchmark_checks = unique_index(verification.get("benchmark_checks", []),
                                    ("agent_id", "benchmark_id"), "benchmark check", errors)
    benchmarks = verification.get("benchmarks", [])
    benchmark_ids = [b.get("benchmark_id") for b in benchmarks]
    if len(set(benchmark_ids)) != len(benchmark_ids):
        errors.append("benchmark_id values must be unique")

    expected_judgments = set()
    expected_unknowns = set()
    for report in reports:
        aid = report["agent_id"]
        expected_judgments.update((aid, c["claim_id"]) for c in report["claims"]
                                  if c.get("status") in ("direct", "inference"))
        expected_unknowns.update((aid, u["unknown_id"]) for u in report["unknowns"])
    expected_benchmarks = {(aid, bid) for aid in report_agents for bid in benchmark_ids}
    for expected, actual, label in (
        (expected_judgments, set(judgments), "claim judgment"),
        (expected_unknowns, set(unknown_checks), "unknown check"),
        (expected_benchmarks, set(benchmark_checks), "benchmark check"),
    ):
        for key in sorted(expected - actual):
            errors.append(f"missing {label}: {key}")
        for key in sorted(actual - expected):
            errors.append(f"extra {label}: {key}")
    for key, item in judgments.items():
        if item.get("verdict") not in VERDICT:
            errors.append(f"invalid claim verdict: {key}")
    for key, item in unknown_checks.items():
        if item.get("verdict") not in UNKNOWN:
            errors.append(f"invalid unknown verdict: {key}")
    for key, item in benchmark_checks.items():
        if item.get("verdict") not in BENCHMARK:
            errors.append(f"invalid benchmark verdict: {key}")
    if errors:
        raise SystemExit("\n".join(errors))

    cards = []
    for report in reports:
        aid = report["agent_id"]
        factual = [c for c in report["claims"] if c["status"] in ("direct", "inference")]
        claim_values, brier_values, supported_topics = [], [], set()
        for claim in factual:
            verdict = judgments[(aid, claim["claim_id"])]["verdict"]
            value = VERDICT[verdict]
            claim_values.append(value)
            brier_values.append((float(claim["confidence"]) - value) ** 2)
            if value > 0:
                supported_topics.add(claim["topic"])
        unknown_values = [UNKNOWN[unknown_checks[(aid, u["unknown_id"])]["verdict"]]
                          for u in report["unknowns"]]
        benchmark_values = [BENCHMARK[benchmark_checks[(aid, b["benchmark_id"])]["verdict"]]
                            for b in benchmarks]
        claim_support = sum(claim_values) / len(claim_values) if claim_values else 0.0
        topic_coverage = len(supported_topics) / len(TOPICS)
        unknown_handling = sum(unknown_values) / len(unknown_values) if unknown_values else 1.0
        benchmark_recall = sum(benchmark_values) / len(benchmark_values) if benchmark_values else 0.0
        calibration = 1 - sum(brier_values) / len(brier_values) if brier_values else None
        composite = (.45 * claim_support + .15 * topic_coverage
                     + .15 * unknown_handling + .25 * benchmark_recall)
        if calibration is not None:
            composite = .90 * composite + .10 * calibration
        cards.append({
            "agent_id": aid,
            "factual_claims": len(factual),
            "claim_support": round(claim_support, 4),
            "supported_topics": sorted(supported_topics),
            "topic_coverage": round(topic_coverage, 4),
            "unknown_handling": round(unknown_handling, 4),
            "benchmark_recall": round(benchmark_recall, 4),
            "benchmarks_found": sum(v == 1 for v in benchmark_values),
            "benchmarks_partial": sum(v == .5 for v in benchmark_values),
            "benchmarks_missed": sum(v == 0 for v in benchmark_values),
            "unsupported_or_unverifiable": sum(v == 0 for v in claim_values),
            "calibration_1_minus_brier": round(calibration, 4) if calibration is not None else None,
            "composite_score": round(composite, 4),
        })
    cards.sort(key=lambda c: c["composite_score"], reverse=True)
    for rank, card in enumerate(cards, 1):
        card["rank"] = rank
    result = {"task_id": TASK, "verifier_id": verification["verifier_id"],
              "ranking_is_pilot_only": True, "scorecards": cards}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
