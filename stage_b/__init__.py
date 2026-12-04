"""Stage B of the Europe-wide funnel: per-candidate enrichment (steps 2-8). Each module reads sites only
through hydro_common.load_candidates and writes to auto/stage_b/<id>/; stage C copies the top 15 per
country into sites/<id>/."""
import pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
OUT = ROOT / "auto" / "stage_b"
