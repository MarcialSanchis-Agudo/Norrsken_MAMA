#!/usr/bin/env python3
"""Research agent for blocks 1-2: fills the fields that no open dataset has, with a source for each.

For each plant it asks Claude (with Anthropic's server-side web search and web fetch) to find:
  head_m                 plant head (fallhöjd), from operator, Wikipedia, Vattenfall/Statkraft/Uniper pages
  tailrace               where turbine water re-enters the river (tunnel/canal outlet), lat/lon if stated
  downstream_control     is the reach the head of the next plant's reservoir; its regulated levels
                         (dämningsgräns / sänkningsgräns, m above sea level) from water-court rulings or operators
  depth_hints            any depth / bathymetry / dredging numbers for the 1 km below the plant
  max_turbine_flow_m3s   utbyggnadsvattenföring, if published (caps the turbine flow in block 2)
Each value comes with the URL and a short quote, so blocks 3-5 can log it as evidence and a person can check it.

Step 1 is a research call (web tools). Step 2 is a cheap call with structured output that turns the
notes into strict JSON. Nothing is invented: missing means null.

Usage:
  pip install anthropic pandas
  ant auth login        # or set ANTHROPIC_API_KEY
  python 05_agent_enrich.py --ids H716 H326 H385 H361 H737           # the team's five sites
  python 05_agent_enrich.py --from-screen 30                          # top 30 of auto/screen_all.csv
  python 05_agent_enrich.py --ids H326 --apply                        # also fill empty fields in sites/<id>/site.json
Options: --model (default claude-opus-5-5), --budget-usd (default 10, hard stop), --dry-run (prints prompts only)

Spend: printed per site and in total from the API's own usage numbers. Prices below are list prices
when this was written; check https://www.anthropic.com/pricing before relying on the estimate.
"""
import argparse, json, pathlib, sys, time

import pandas as pd

PRICES = {  # USD per million tokens (input, output); check the pricing page
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
WEB_SEARCH_USD = 10 / 1000   # per search; check the pricing page
FORMAT_MODEL = "claude-haiku-5-5"   # step 2 only reformats notes into JSON

SYSTEM = """You research Swedish hydropower plants for a hydrokinetic screening (floating turbines in the
1 km of river below a plant's outlet). Find facts on the web and report them with their source.
Rules: never estimate or guess a number; if you cannot find it, say "not found". Prefer primary sources:
the operator (Vattenfall, Statkraft, Uniper, Fortum, Skellefteå Kraft, Jämtkraft...), Swedish Wikipedia,
water-court rulings (vattendom, Mark- och miljödomstolen), Länsstyrelsen, SMHI, Havs- och vattenmyndigheten.
Search in Swedish as well as English (fallhöjd, utbyggnadsvattenföring, dämningsgräns, sänkningsgräns,
utskov, utloppstunnel, kraftverkets utlopp). For every value give the URL and a short verbatim quote."""

TASK = """Plant: {name} (JRC id {id}), river {river}, about {mw} MW, JRC point lat {lat:.5f}, lon {lon:.5f}.
{extra}
Find:
1. Head (fallhöjd) in metres.
2. Where the turbine water leaves the plant and re-enters the river: tailrace tunnel or canal, its length,
   and the outlet location (coordinates or a clear description relative to landmarks).
3. The next hydropower plant downstream on the same river, and whether the river below {name} is that
   plant's reservoir. If so, its regulated levels: dämningsgräns (high) and sänkningsgräns (low),
   in metres above sea level, and the height system if stated (RH 2000, RH 70, RH 00, or local).
4. Maximum turbine flow (utbyggnadsvattenföring) in m3/s.
5. Any depth, bathymetry or dredging information for the river within about 1 km below the outlet.
End with a short list of the facts found, each with value, unit, URL and quote, and the items not found."""

NUM = {"type": "object", "additionalProperties": False, "required": ["value", "url", "quote"],
       "properties": {"value": {"type": ["number", "null"]}, "url": {"type": ["string", "null"]},
                      "quote": {"type": ["string", "null"]}}}

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["head_m", "tailrace", "downstream", "max_turbine_flow_m3s", "depth_hints", "not_found"],
    "properties": {
        "head_m": NUM,
        "max_turbine_flow_m3s": NUM,
        "tailrace": {
            "type": "object", "additionalProperties": False,
            "required": ["description", "length_m", "outlet_lat", "outlet_lon", "url", "quote"],
            "properties": {"description": {"type": ["string", "null"]}, "length_m": {"type": ["number", "null"]},
                           "outlet_lat": {"type": ["number", "null"]}, "outlet_lon": {"type": ["number", "null"]},
                           "url": {"type": ["string", "null"]}, "quote": {"type": ["string", "null"]}}},
        "downstream": {
            "type": "object", "additionalProperties": False,
            "required": ["next_plant", "reach_is_reservoir", "high_level_m", "low_level_m", "height_system", "url", "quote"],
            "properties": {"next_plant": {"type": ["string", "null"]},
                           "reach_is_reservoir": {"type": ["boolean", "null"]},
                           "high_level_m": {"type": ["number", "null"]}, "low_level_m": {"type": ["number", "null"]},
                           "height_system": {"type": ["string", "null"]},
                           "url": {"type": ["string", "null"]}, "quote": {"type": ["string", "null"]}}},
        "depth_hints": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["text", "url"],
            "properties": {"text": {"type": "string"}, "url": {"type": "string"}}}},
        "not_found": {"type": "array", "items": {"type": "string"}},
    },
}


def cost(model, usage):
    pin, pout = PRICES.get(model, PRICES["claude-opus-5-5"])
    tin = (usage.input_tokens or 0) + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * 1.25 \
        + (getattr(usage, "cache_read_input_tokens", 0) or 0) * 0.1
    usd = tin * pin / 1e6 + (usage.output_tokens or 0) * pout / 1e6
    stu = getattr(usage, "server_tool_use", None)
    n_search = (getattr(stu, "web_search_requests", 0) or 0) if stu else 0
    return usd + n_search * WEB_SEARCH_USD, n_search


def research(client, model, site):
    """Step 1: web research. Returns (notes_text, usd, n_search)."""
    extra = f"Possible next plant downstream (from our river network): {site['next']}." if site.get("next") else ""
    messages = [{"role": "user", "content": TASK.format(extra=extra, **site)}]
    tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": 8},
             {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 6}]
    usd, searches = 0.0, 0
    for _ in range(6):   # pause_turn resumes; server tools run on Anthropic's side
        resp = client.beta.messages.create(
            model=model, max_tokens=16000, system=SYSTEM, tools=tools, messages=messages,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
        c, s = cost(resp.model if resp.model in PRICES else model, resp.usage); usd += c; searches += s
        if resp.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": resp.content}); continue
        if resp.stop_reason == "refusal":
            return None, usd, searches
        break
    text = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    return text, usd, searches


def to_json(client, notes):
    """Step 2: notes -> strict JSON with a small model and structured output."""
    resp = client.messages.create(
        model=FORMAT_MODEL, max_tokens=4000,
        output_config={"format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content":
                   "Convert these research notes into the JSON schema. Copy numbers, URLs and quotes exactly; "
                   "use null where the notes say not found or give no source. Notes:\n\n" + notes}],
    )
    text = next(b.text for b in resp.content if b.type == "text")
    return json.loads(text), cost(FORMAT_MODEL, resp.usage)[0]


def apply_to_site(sd, f, model):
    """Fill only EMPTY fields in site.json; mark them as found by the agent."""
    sj = sd / "site.json"
    if not sj.exists():
        return []
    s = json.loads(sj.read_text()); changed = []
    tag = f"agent ({model}) web research, {time.strftime('%Y-%m-%d')}; check the quote"
    h = f["head_m"]
    if s.get("plant", {}).get("head_m") is None and h["value"] is not None:
        s["plant"]["head_m"] = h["value"]; s["plant"]["head_source"] = f"{h['url']} \"{h['quote']}\" [{tag}]"; changed.append("head_m")
    d = f["downstream"]; dc = s.get("downstream_control", {"type": "unknown"})
    if dc.get("type", "unknown") == "unknown" and d["reach_is_reservoir"] is not None:
        level = d["low_level_m"]   # low water matters for the depth criterion
        s["downstream_control"] = {"type": "reservoir" if d["reach_is_reservoir"] else "free",
                                   "level_m": level if d["reach_is_reservoir"] else None,
                                   "level_high_m": d["high_level_m"], "height_system": d["height_system"],
                                   "next_plant": d["next_plant"],
                                   "source": f"{d['url']} \"{d['quote']}\" [{tag}]"}
        changed.append("downstream_control")
    t = f["tailrace"]
    if not s.get("outlet", {}).get("verified") and t["outlet_lat"] is not None and t["outlet_lon"] is not None:
        s["outlet_candidate"] = {"lat": t["outlet_lat"], "lon": t["outlet_lon"], "description": t["description"],
                                 "source": f"{t['url']} \"{t['quote']}\" [{tag}]",
                                 "note": "copy to outlet and set verified after a look at imagery"}
        changed.append("outlet_candidate")
    if changed:
        sj.write_text(json.dumps(s, indent=1, ensure_ascii=False))
    return changed


def load_targets(a):
    rows = []
    if a.from_screen:
        t = pd.read_csv("auto/screen_all.csv").head(a.from_screen)
        for r in t.itertuples():
            rows.append({"id": r.id, "next": getattr(r, "next_plant_downstream", "") if isinstance(getattr(r, "next_plant_downstream", ""), str) else ""})
    for i in a.ids or []:
        rows.append({"id": i, "next": ""})
    jrc = pd.read_csv("jrc-hydro-power-plant-database.csv").set_index("id")
    out = []
    for r in rows:
        j = jrc.loc[r["id"]]
        sj = pathlib.Path("sites") / r["id"] / "site.json"
        river = json.loads(sj.read_text()).get("river") if sj.exists() else None
        out.append({"id": r["id"], "name": str(j["name"]).split(" ")[0], "river": river or "unknown",
                    "mw": j["installed_capacity_MW"], "lat": j["lat"], "lon": j["lon"], "next": r["next"]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", nargs="*"); ap.add_argument("--from-screen", type=int, default=0)
    ap.add_argument("--model", default="claude-opus-5-5"); ap.add_argument("--budget-usd", type=float, default=10.0)
    ap.add_argument("--apply", action="store_true"); ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    targets = load_targets(a)
    if not targets:
        sys.exit("give --ids or --from-screen N")
    if a.dry_run:
        for t in targets:
            print(TASK.format(extra="", **t)); print("-" * 60)
        return
    import anthropic
    client = anthropic.Anthropic()
    spent = 0.0
    for t in targets:
        if spent >= a.budget_usd:
            print(f"budget of ${a.budget_usd:.2f} reached; stopping before {t['id']}", file=sys.stderr); break
        out = pathlib.Path("sites") / t["id"]; out.mkdir(parents=True, exist_ok=True)
        cache = out / "agent_findings.json"
        if cache.exists():
            print(f"{t['id']}: cached, skipped"); f = json.loads(cache.read_text())["findings"]
        else:
            try:
                notes, usd, ns = research(client, a.model, t)
            except anthropic.APIStatusError as e:
                print(f"{t['id']}: API error {e.status_code}: {e.message}", file=sys.stderr); continue
            spent += usd
            if notes is None:
                print(f"{t['id']}: declined, ${usd:.3f}"); continue
            f, usd2 = to_json(client, notes); spent += usd2
            cache.write_text(json.dumps({"model": a.model, "date": time.strftime("%Y-%m-%d"), "notes": notes,
                                         "findings": f, "usd": round(usd + usd2, 4), "searches": ns},
                                        indent=1, ensure_ascii=False))
            print(f"{t['id']} {t['name']}: head={f['head_m']['value']} reservoir={f['downstream']['reach_is_reservoir']} "
                  f"low={f['downstream']['low_level_m']} Qmax={f['max_turbine_flow_m3s']['value']}  "
                  f"${usd + usd2:.3f} ({ns} searches), total ${spent:.2f}")
        if a.apply:
            ch = apply_to_site(out, f, a.model)
            if ch:
                print(f"   filled in site.json: {', '.join(ch)}")
    print(f"total spend this run: ${spent:.2f}")


if __name__ == "__main__":
    main()
