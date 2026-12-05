#!/usr/bin/env python3
"""Normalize the two raw round-two reports to the shared scorer contract."""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"

for source in sorted(RAW.glob("agent_*.json")):
    report = json.loads(source.read_text(encoding="utf-8"))
    claims = []
    for c in report["claims"]:
        src = c.get("source") or {}
        claims.append({
            "claim_id": c["claim_id"],
            "topic": c["topic"],
            "claim": c.get("claim_text", c.get("claim", "")),
            "status": c["status"],
            "confidence": c["confidence"],
            "evidence": ([{
                "url": src["url"],
                "publisher": src.get("publisher", ""),
                "title": src.get("title", ""),
                "accessed_at_utc": src.get("access_date", ""),
                "locator": src.get("locator", src.get("page_or_section_locator", "")),
                "support_paraphrase": src.get("supporting_paraphrase", ""),
            }] if src else []),
        })
    unknowns = []
    for u in report["unknowns"]:
        unknowns.append({
            "unknown_id": u["unknown_id"],
            "topic": u["topic"],
            "question": u.get("question", u.get("why_unresolved", "")),
            "search_attempt": u.get("search_attempt", ""),
            "why_unresolved": u.get("why_unresolved", ""),
        })
    normalized = {
        "task_id": "H737-SOURCE-COMP-002",
        "agent_id": report["agent_id"],
        "run_id": report["run_id"],
        "model_or_tool": report.get("model_or_tool", "not reported"),
        "claims": claims,
        "unknowns": unknowns,
        "method_note": report.get("method_note", ""),
    }
    target = ROOT / ("agent_a.json" if report["agent_id"].endswith("_a") else "agent_b.json")
    target.write_text(json.dumps(normalized, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(target.name, len(claims), "claims", len(unknowns), "unknowns")
