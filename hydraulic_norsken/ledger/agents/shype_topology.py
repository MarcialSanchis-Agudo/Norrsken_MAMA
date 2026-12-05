"""Agent: does a subcatchment just downstream of the plant hold a lake (SMHI S-HYPE)?

Usage: python3 ledger/agents/shype_topology.py --site <id> [--root .]
Prints one JSON proposal for reservoir_control: 1 if the first or second subcatchment below the plant's own has a
lake in S-HYPE, else 0. A proxy: S-HYPE may represent a narrow river reservoir without a lake object, so a 0 here
is weaker than a level comparison. Reads only sites/<id>/site.json (written by Block 1 from the SMHI answers).
"""
import argparse
import json
import os


def propose(root, site):
    base = {"input": "reservoir_control", "kind": "model", "by": "agent.shype_topology"}
    p = os.path.join(root, "sites", site, "site.json")
    s = json.load(open(p, encoding="utf-8"))
    chain = (s.get("shype") or {}).get("chain") or []
    below = chain[1:3]
    if not below:
        return {**base, "value": None, "source": "no S-HYPE chain below the plant in site.json; abstains"}
    lake = [c["subid"] for c in below if c.get("has_lake")]
    return {**base, "value": 1 if lake else 0,
            "detail": {"subids_below": [c["subid"] for c in below], "with_lake": lake},
            "source": f"SMHI S-HYPE via site.json: subcatchments {[c['subid'] for c in below]} below subid "
                      f"{chain[0]['subid']}; lake in {lake if lake else 'none'}"}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--root", default=".")
    a = ap.parse_args()
    print(json.dumps(propose(a.root, a.site), ensure_ascii=False))
