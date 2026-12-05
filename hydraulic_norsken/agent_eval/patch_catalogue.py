import json, sys
p = sys.argv[1]
c = json.load(open(p, encoding="utf-8"))
if not any(m["id"] == "document_research" for m in c["measurements"]):
    c["measurements"].append({"id": "document_research",
        "name": "Agent research in public documents (water-court judgments, operator pages), checked by a verifier",
        "cost_class": "low", "resolves": ["reservoir_control", "pool_drop_low_m"],
        "what": "whether a reservoir controls the outlet level, and its legal range (dämningsgräns minus sänkningsgräns); 18_agent_findings.py logs it"})
    open(p, "w", encoding="utf-8").write(json.dumps(c, indent=2, ensure_ascii=False) + "\n")
    print("added document_research")
else:
    print("already there")
