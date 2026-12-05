"""File contract shared by all blocks (PLAN.md section 0): sites/<site_id>/...

Only this module reads or writes contract files from Python. The Node ledger (ledger/ledger.mjs)
implements the same state-version and evidence-chain rules; test_ledger.mjs checks they agree.
"""
import csv
import datetime as _dt
import hashlib
import json
import os

STATE_FILES = ("site.json", "reach.csv", "discharge.csv", "priors.json")
# model code and settings, relative to the project root: a change here makes every result stale
MODEL_FILES = ("hk/section.py", "hk/backwater.py", "hk/montecarlo.py", "hk/nextmeas.py",
               "12_hydraulic_twin.py", "13_next_measurement.py", "measurement_catalogue.json")
# kinds used by Blocks 1 and 2 in priors.json, mapped to the three evidence kinds
KIND_ALIASES = {"measured": "observation", "derived": "model"}
EVIDENCE_FIELDS = ("need", "value", "kind", "source", "retrieved_at", "by")
KINDS = ("observation", "model", "assumption")
CLASS_HI, CLASS_LO = 0.8, 0.2  # fixed in PLAN.md, not tuned


def classify(p, labels=("suitable", "unsuitable", "uncertain")):
    if p >= CLASS_HI:
        return labels[0]
    if p <= CLASS_LO:
        return labels[1]
    return labels[2]


def site_dir(root, site_id):
    return os.path.join(root, "sites", site_id)


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, sort_keys=False, allow_nan=False)   # NaN is not JSON: fail here, not in the ledger
        f.write("\n")
    os.replace(tmp, path)


def read_reach(path):
    """Stations, widths and width standard deviations. Refuses a template with empty widths."""
    s, w, sd = [], [], []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if (row.get("width_m") or "").strip().lower() in ("", "nan"):
                raise ValueError(f"{path}: width_m is empty at s_m = {row.get('s_m')}; measure it or run tools/provisional_site.py")
            s.append(float(row["s_m"]))
            w.append(float(row["width_m"]))
            sd_txt = (row.get("width_sd_m") or "").strip().lower()
            sd.append(0.0 if sd_txt in ("", "nan") else float(sd_txt))
    return s, w, sd


def sample_version(sdir):
    """Hash of the site's input files and of the model code: what the Monte Carlo draws depend on."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(sdir)))
    h = hashlib.sha256()
    for base, names in ((sdir, STATE_FILES), (root, MODEL_FILES)):
        for name in names:
            p = os.path.join(base, name)
            if os.path.exists(p):
                with open(p, "rb") as f:
                    digest = hashlib.sha256(f.read()).hexdigest()
                h.update(f"{name}\0{digest}\n".encode())
    return "sha256:" + h.hexdigest()


def observation_entries(sdir):
    """The latest evidence line of each measurement (need 'measure.<id>'), as (raw line, entry)."""
    path = os.path.join(sdir, "evidence.jsonl")
    latest = {}
    if os.path.exists(path):
        with open(path, "rb") as f:
            for raw in f:
                line = raw.rstrip(b"\n")
                if not line.strip():
                    continue
                e = json.loads(line)
                if str(e.get("need", "")).startswith("measure.") and isinstance(e.get("value"), dict):
                    latest[e["need"]] = (line, e)
    return [latest[k] for k in sorted(latest)]


def observations(sdir):
    """Measured inputs as a list of {input, value, sd, from, kind}. Entries without an sd are skipped."""
    out = []
    for _, e in observation_entries(sdir):
        for name, v in e["value"].items():
            if isinstance(v, dict) and "value" in v and float(v.get("sd") or 0) > 0:
                out.append({"input": name, "value": float(v["value"]), "sd": float(v["sd"]), "from": e["need"], "kind": e["kind"]})
    return out


def state_version(sdir):
    """sample_version plus the measurements on record. Results are stale if inputs, code or measurements change."""
    h = hashlib.sha256(sample_version(sdir).encode())
    for line, e in observation_entries(sdir):
        h.update(b"\n" + e["need"].encode() + b"\0" + hashlib.sha256(line).hexdigest().encode())
    return "sha256:" + h.hexdigest()


def _last_line(path):
    if not os.path.exists(path):
        return None
    last = None
    with open(path, "rb") as f:
        for line in f:
            if line.strip():
                last = line.rstrip(b"\n")
    return last


def append_evidence(sdir, need, value, kind, source, by, state=None):
    """Append one entry to evidence.jsonl. Each entry stores the hash of the previous line, so
    edits or deletions of earlier entries are detectable (ledger.mjs `check`)."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    path = os.path.join(sdir, "evidence.jsonl")
    prev = _last_line(path)
    entry = {
        "need": need,
        "value": value,
        "kind": kind,
        "source": source,
        "retrieved_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "by": by,
        "state_version": state if state is not None else state_version(sdir),
        "prev": None if prev is None else "sha256:" + hashlib.sha256(prev).hexdigest(),
    }
    with open(path, "ab") as f:
        f.write(json.dumps(entry, sort_keys=False, ensure_ascii=False).encode("utf-8") + b"\n")
    return entry


def read_evidence(sdir):
    path = os.path.join(sdir, "evidence.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
