"""Agent: is the reach below the plant the head of the next reservoir? From regulated levels and heads.

Usage: python3 ledger/agents/nap_levels.py --site <id>
Prints one JSON proposal for reservoir_control: 1 (pool), 0 (free) or null (abstains).

Source: Länsstyrelsen Västernorrland, "Bilaga 1, Information om anläggningarna, Ångermanälven och Vojmån"
(2024-06-14). Values extracted by a fetch tool (not viewed by eye); checked in
docs/net_energy/verify_reach_and_rotor.py. Tailwater = own DG - head; pool if it lies within the next
reservoir's regulation amplitude + 0.5 m (heads are printed to about the metre).
"""
import argparse
import json

SRC = "Länsstyrelsen Västernorrland, Bilaga 1 Ångermanälven och Vojmån (2024-06-14)"
# site id: (plant, head_m, own DG_m, next reservoir, next DG_m, next amplitude_m, sections)
TABLE = {
    "H766": ("Stenkullafors", 24.0, 326.5, "Åsele", 303.0, 0.35, "12.4, 14.4"),
    "H617": ("Hällby", 29.0, 292.00, "Gulsele", 263.20, 1.25, "15.5, 16.4"),
    "H697": ("Gulsele (JRC 'Hallby Gulsele')", 28.7, 263.20, "Degerforsen", 234.50, 1.25, "16.4, 17.4"),
    "H757": ("Edensforsen", 28.0, 210.50, "Långbjörn", 182.00, 1.00, "18.4, 20.4"),
    "H533": ("Långbjörn", 34.0, 182.00, "Lasele", 148.2, 1.50, "20.4, 21.5.1"),
    "H361": ("Lasele", 54.0, 148.2, "Nämforsen", 94.00, 1.00, "21.4, 23.5.1"),
    "H385": ("Moforsen", 28.1, 71.50, "Forsmo", 43.40, 1.60, "24.4, 25.5.1"),
    "H326": ("Forsmo", 33.0, 43.40, "Sollefteå", 10.25, 1.25, "25.4, 26.4"),
    "H402": ("Stalon (from Kultsjön)", 199.0, 542.21, "Malgomaj (lake)", 343.5, 6.5, "7.4, 8.4, 9.1"),
}
LAST = {"H716": ("Sollefteå", 9.2, 10.25, "26.4 (RH00)")}


def propose(site):
    base = {"input": "reservoir_control", "kind": "model", "by": "agent.nap_levels"}
    if site in TABLE:
        name, head, dg, nxt, ndg, amp, sec = TABLE[site]
        gap = dg - head - ndg
        pool = abs(gap) <= amp + 0.5
        return {**base, "value": 1 if pool else 0,
                "detail": {"plant": name, "tailwater_m": round(dg - head, 2), "next": nxt, "next_dg_m": ndg,
                           "gap_m": round(gap, 2), "next_amplitude_m": amp},
                "source": f"{SRC}, sections {sec}: tailwater {dg - head:.2f} m vs {nxt} DG {ndg} m (gap {gap:+.2f} m)"}
    if site in LAST:
        name, head, dg, sec = LAST[site]
        return {**base, "value": 0,
                "detail": {"plant": name, "tailwater_m": round(dg - head, 2), "next": "sea, no plant downstream"},
                "source": f"{SRC}, section {sec}: last plant, tailwater {dg - head:.2f} m RH00, about 1 m above the "
                          f"sea datum; no reservoir below"}
    return {**base, "value": None, "source": "plant not in the appendix table; abstains"}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    print(json.dumps(propose(ap.parse_args().site), ensure_ascii=False))
