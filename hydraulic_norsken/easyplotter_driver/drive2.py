"""Run several command transactions in the local EasyPlotter web app, in order, and save any exported PNG.

usage: python3 drive2.py <plan.json> <outdir>
plan.json: {"transactions": [[cmd, ...], [cmd, ...], ...], "viewport": [w, h]}
"""
import json, sys, os
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
JS = """async ([m,p,b]) => { const r = await fetch(p, {method:m, credentials:'same-origin',
 headers:{'Content-Type':'application/json','x-easyplotter-session':window.__EASYPLOTTER_SESSION__},
 body: b===null?undefined:JSON.stringify(b)}); return {status:r.status, body: await r.text()}; }"""

plan = json.load(open(sys.argv[1]))
outdir = sys.argv[2]
os.makedirs(outdir, exist_ok=True)
w, h = plan.get("viewport", [1400, 1000])
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, accept_downloads=True)
    page = ctx.new_page()
    page.on("console", lambda m: m.type == "error" and "404" not in m.text and print("console:", m.text[:300]))
    page.on("download", lambda d: (d.save_as(os.path.join(outdir, d.suggested_filename)), print("saved", d.suggested_filename)))
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_timeout(2500)
    page.get_by_text("Visualize", exact=True).first.click()
    page.wait_for_timeout(1200)
    api = lambda m, path, body=None: page.evaluate(JS, [m, path, body])
    for i, cmds in enumerate(plan["transactions"]):
        r = api("POST", "/api/application-transactions", {"mode": "plotty", "atomic": False, "commands": cmds})
        tid = json.loads(r["body"])["id"]
        for _ in range(240):
            s = json.loads(api("GET", f"/api/application-transactions/{tid}")["body"])
            if s["status"] in ("completed", "cancelled", "expired"):
                break
            page.wait_for_timeout(400)
        res = s.get("result", {})
        bad = [c for c in (res.get("commands") or res.get("results") or []) if isinstance(c, dict) and c.get("status") not in ("success", "succeeded", "completed")]
        print(f"tx{i}:", s["status"], res.get("status"), json.dumps(res.get("error"))[:400] if res.get("error") else "", json.dumps(bad)[:600] if bad else "")
        page.wait_for_timeout(1500)
    page.wait_for_timeout(2500)
    page.evaluate("""() => { for (const el of document.querySelectorAll('body *')) { const cs = getComputedStyle(el); if (cs.position === 'fixed') { const r = el.getBoundingClientRect(); if (r.width < 120 && r.height < 120 && r.bottom > innerHeight - 140) el.style.visibility = 'hidden'; } } }""")
    page.wait_for_timeout(300)
    page.screenshot(path=os.path.join(outdir, "_screen.png"))
    b.close()
