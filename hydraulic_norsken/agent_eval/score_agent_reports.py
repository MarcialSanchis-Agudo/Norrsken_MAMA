#!/usr/bin/env python3
"""Score reports against independent claim judgments, unknown checks and benchmarks."""
import argparse,json
from pathlib import Path
TASK="H737-SOURCE-COMP-001"
TOPICS=("river_location","tailrace_outlet","downstream_control","water_levels","geometry_bathymetry","flow_operations")
VERDICT={"supported":1.0,"partly_supported":0.5,"unsupported":0.0,"unverifiable":0.0}
BENCH={"found":1.0,"partly_found":0.5,"missed":0.0}
def load(p): return json.loads(Path(p).read_text(encoding="utf-8"))
def main():
 ap=argparse.ArgumentParser(description=__doc__); ap.add_argument("--reports",nargs="+",required=True,type=Path); ap.add_argument("--verification",required=True,type=Path); ap.add_argument("--output",required=True,type=Path); a=ap.parse_args()
 reports=[load(p) for p in a.reports]; ver=load(a.verification); errors=[]
 for p,r in zip(a.reports,reports):
  if r.get("task_id")!=TASK: errors.append(f"{p}: wrong task_id")
  ids=set()
  for c in r.get("claims",[]):
   if c.get("claim_id") in ids: errors.append(f"{p}: duplicate claim id")
   ids.add(c.get("claim_id"))
   if c.get("topic") not in TOPICS: errors.append(f"{p}: invalid topic")
   if c.get("status") in ("direct","inference") and not c.get("evidence"): errors.append(f"{p}: factual claim lacks evidence")
  for u in r.get("unknowns",[]):
   if not all(u.get(k) for k in ("unknown_id","topic","question","search_attempt","why_unresolved")): errors.append(f"{p}: incomplete unknown")
 if ver.get("task_id")!=TASK: errors.append("wrong verification task_id")
 if errors: raise SystemExit("\n".join(errors))
 js={(x["agent_id"],x["claim_id"]):x for x in ver["judgments"]}; us={(x["agent_id"],x["unknown_id"]):x for x in ver["unknown_checks"]}; bs={(x["agent_id"],x["benchmark_id"]):x for x in ver["benchmark_checks"]}
 cards=[]
 for r in reports:
  aid=r["agent_id"]; factual=[c for c in r["claims"] if c["status"] in ("direct","inference")]; vals=[]; briers=[]; supported=set(); unsupported=0
  for c in factual:
   x=js.get((aid,c["claim_id"]))
   if not x: raise SystemExit(f"missing claim judgment {aid}/{c['claim_id']}")
   val=VERDICT[x["verdict"]]; vals.append(val); briers.append((c["confidence"]-val)**2)
   if val>0: supported.add(c["topic"])
   if val==0: unsupported+=1
  for u in r["unknowns"]:
   if (aid,u["unknown_id"]) not in us: raise SystemExit(f"missing unknown check {aid}/{u['unknown_id']}")
  bvals=[]
  for b in ver["benchmarks"]:
   x=bs.get((aid,b["benchmark_id"]))
   if not x: raise SystemExit(f"missing benchmark check {aid}/{b['benchmark_id']}")
   bvals.append(BENCH[x["verdict"]])
  support=sum(vals)/len(vals) if vals else 0; coverage=len(supported)/len(TOPICS); unknown=sum(us[(aid,u["unknown_id"])]["verdict"]=="appropriately_unknown" for u in r["unknowns"])/len(r["unknowns"]) if r["unknowns"] else 1; recall=sum(bvals)/len(bvals) if bvals else 0; cal=1-sum(briers)/len(briers) if briers else None
  score=.45*support+.15*coverage+.15*unknown+.25*recall
  if cal is not None: score=.9*score+.1*cal
  cards.append({"agent_id":aid,"factual_claims":len(factual),"claim_support":round(support,4),"supported_topics":sorted(supported),"topic_coverage":round(coverage,4),"unknown_handling":round(unknown,4),"benchmark_recall":round(recall,4),"benchmarks_found":sum(v==1 for v in bvals),"benchmarks_partial":sum(v==.5 for v in bvals),"benchmarks_missed":sum(v==0 for v in bvals),"unsupported_or_unverifiable":unsupported,"calibration_1_minus_brier":round(cal,4) if cal is not None else None,"composite_score":round(score,4)})
 cards.sort(key=lambda x:x["composite_score"],reverse=True)
 for i,c in enumerate(cards,1): c["rank"]=i
 out={"task_id":TASK,"verifier_id":ver["verifier_id"],"ranking_is_pilot_only":True,"scorecards":cards}; a.output.parent.mkdir(parents=True,exist_ok=True); a.output.write_text(json.dumps(out,indent=2,ensure_ascii=False)+"\n",encoding="utf-8"); print(json.dumps(out,indent=2,ensure_ascii=False))
if __name__=="__main__": main()
