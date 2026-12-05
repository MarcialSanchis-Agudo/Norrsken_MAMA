"""sha256 of every code file this certification covers. Run from the repository root:
    python3 docs/certification/fingerprint.py > docs/certification/fingerprint.txt
The certificate applies to exactly these bytes; any other version is not certified."""
import glob
import hashlib
import os

FILES = sorted(set(
    glob.glob("hk/*.py") + ["run_block3.py", "run_block4.py", "run_scenarios.py", "ingest_site.py", "plan_campaign.py",
                            "measurement_catalogue.json", "ledger/ledger.mjs", "ledger/agents.json", "ledger/feedback.mjs",
                            "ledger/feedback_agents.json"] + glob.glob("ledger/agents/*.py") + glob.glob("ledger/vendor/plh/*.mjs")
    + glob.glob("hk/vendor_surd/*.py")))
for f in FILES:
    if os.path.isfile(f):
        print(hashlib.sha256(open(f, "rb").read()).hexdigest(), f)
