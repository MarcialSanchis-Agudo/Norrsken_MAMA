"""Write EasyPlotter command plans for the four slide figures, with readable column names as axis titles."""
import json
import numpy as np
import pandas as pd

D = "/home/claude/hn/"
NAN = np.nan
BLUE, RED, AMBER, GREEN, SLATE, LIGHT, COAST = "#1a83db", "#ce5248", "#b17100", "#599315", "#475569", "#cbd5e1", "#94a3b8"


def series(cmds, sid, path, x, y, style):
    if sid > 1:
        cmds.append({"name": "plotty.series.create", "input": {"label": style["label"]}})
    cmds.append({"name": "plotty.dataset.load", "input": {"path": D + path, "reader": "auto", "seriesId": sid}})
    cmds.append({"name": "plotty.series.set-data", "input": {"seriesId": sid, "x": x, "y": y}})
    cmds.append({"name": "plotty.series.set-style", "input": {"seriesId": sid, **style}})


def finish(title, extra=(), viewport=None, legend=None, labels=()):
    t = [*extra]
    t += [{"name": "plotty.series.set-style", "input": {"seriesId": i + 1, "label": l}} for i, l in enumerate(labels)]
    if viewport:
        t.append({"name": "plotty.plot.set-viewport", "input": viewport})
    if legend:
        t.append({"name": "plotty.series.set-legend", "input": {"seriesId": 1, **legend}})
    t.append({"name": "plotty.plot.generate", "input": {}})
    return t


plans = {}

# Funnel
f = json.load(open(D + "funnel.json"))
stages = ["All plants", "On a river", "Pass first screen", "Through the twin", "Uncertain", "Suitable"]
vals = [f["plants"], f["located"], f["stage_a"], f["twin"], f["uncertain"], f["suitable"]]
pd.DataFrame({"Screening stage": stages, "Number of plants": vals}).to_csv(D + "ep_funnel.csv", index=False)
c = []
series(c, 1, "ep_funnel.csv", "Screening stage", "Number of plants", {"label": "Swedish hydro plants", "plotType": "bar", "color": BLUE})
plans["funnel"] = {"viewport": [1100, 760], "transactions": [c, finish("Screening funnel: 147 Swedish plants → 0 confirmed suitable",
    viewport={"y": [0, 160]}, legend={"x": 0.62, "y": 0.95}, labels=["Plants remaining at each stage"])]}

# Top 12 sites, coloured by class
tw = pd.read_csv(D + "twin_results.csv")
tw["name"] = tw["name"].replace({"Solleftea": "Sollefteå", "Svarthalsforsens": "Svarthålsforsen"})
t = tw.sort_values("p", ascending=False).head(12)
out = pd.DataFrame({"Site": t["name"].values,
                    "Uncertain": np.where(t.cls == "uncertain", t.p, NAN),
                    "Unsuitable": np.where(t.cls != "uncertain", t.p, NAN)})
for k, fn in (("Uncertain", "ep_twin_unc.csv"), ("Unsuitable", "ep_twin_uns.csv")):
    out[["Site", k]].rename(columns={k: "P(qualifying zone)"}).to_csv(D + fn, index=False, na_rep="NaN")
c = []
series(c, 1, "ep_twin_unc.csv", "Site", "P(qualifying zone)", {"label": "Uncertain (0.2–0.8)", "plotType": "scatter", "color": AMBER, "markerSize": 13})
series(c, 2, "ep_twin_uns.csv", "Site", "P(qualifying zone)", {"label": "Unsuitable (< 0.2)", "plotType": "scatter", "color": RED, "markerSize": 13})
ref = [{"name": "plotty.plot.set-reference-lines", "input": {"orientation": "horizontal", "positions": [0.2, 0.8], "enabled": True, "color": SLATE, "width": 1.2, "style": "dash", "opacity": 0.8}}]
plans["twin"] = {"viewport": [1700, 760], "transactions": [c, finish("Digital twin: chance of a qualifying zone, top 12 of 30 sites", ref,
    viewport={"y": [0, 1]}, legend={"x": 0.70, "y": 0.95}, labels=["Uncertain (between 0.2 and 0.8)", "Unsuitable (below 0.2)"])]}

# Olidan, one series per bar so each step gets its own colour
steps = ["Open data only", "+ documented water levels", "+ planned 6.3 m fairway (scenario)"]
p = [0.0838, 0.3718, 0.9651]
o = pd.DataFrame({"Evidence used": steps})
for i in range(3):
    o["P(qualifying zone)"] = [p[j] if j == i else NAN for j in range(3)]
    o.to_csv(D + f"ep_olidan{i}.csv", index=False, na_rep="NaN")
c = []
for i, (lab, col) in enumerate([("Open data only: 0.08", RED), ("+ water levels: 0.37", AMBER), ("+ planned fairway: 0.97 (not built)", GREEN)]):
    series(c, i + 1, f"ep_olidan{i}.csv", "Evidence used", "P(qualifying zone)", {"label": lab, "plotType": "bar", "color": col})
ref = [{"name": "plotty.plot.set-reference-lines", "input": {"orientation": "horizontal", "positions": [0.2, 0.8], "enabled": True, "color": SLATE, "width": 1.2, "style": "dash", "opacity": 0.8}}]
plans["olidan"] = {"viewport": [1100, 760], "transactions": [c, finish("Olidan: what the agent's documents did to the verdict", ref,
    viewport={"y": [0, 1]}, legend={"x": 0.03, "y": 0.95, "orientation": "vertical"}, labels=["Open data only: 0.08", "+ water levels: 0.37", "+ planned fairway: 0.97 (not built yet)"])]}

# Map
cmap = {"x_km": "East (km)", "y_km": "North (km)"}
pd.read_csv(D + "ep_coast_dense.csv").rename(columns=cmap).to_csv(D + "ep2_coast.csv", index=False)
spec = [("ep2_coast.csv", None, {"label": "Coastline and borders", "plotType": "scatter", "color": COAST, "markerSize": 1.0}),
        ("ep2_dropped.csv", "dropped", {"label": "Dropped at first screen (40)", "plotType": "scatter", "color": LIGHT, "markerSize": 5}),
        ("ep2_cand.csv", "candidate_not_run", {"label": "Not yet run in the twin (77)", "plotType": "scatter", "color": SLATE, "markerSize": 5}),
        ("ep2_unsuit.csv", "unsuitable", {"label": "Unsuitable (22)", "plotType": "scatter", "color": RED, "markerSize": 8}),
        ("ep2_uncert.csv", "uncertain", {"label": "Uncertain (8)", "plotType": "scatter", "color": AMBER, "markerSize": 13})]
c = []
for i, (fn, k, st) in enumerate(spec):
    if k:
        pd.read_csv(D + f"sites_{k}.csv")[["x_km", "y_km"]].rename(columns=cmap).to_csv(D + fn, index=False)
    series(c, i + 1, fn, "East (km)", "North (km)", st)
plans["map"] = {"viewport": [1000, 1300], "transactions": [c, finish("Sweden: every hydro plant by screening outcome",
    viewport={"x": [-480, 560], "y": [-760, 760]}, legend={"x": 0.55, "y": 0.04, "orientation": "vertical"}, labels=[x[2]["label"] for x in spec])]}

for k, v in plans.items():
    json.dump(v, open(D + f"plan2_{k}.json", "w"))
print("ok")
