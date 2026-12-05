"""Example data for page tests and screenshots: the fictional tickets in testdaten/, with
delays stored directly (no network). Minutes per order number as testdaten/README.md
describes them; a missing entry means no delay data yet.

    python -m tests.beispiel <folder>   fills a data folder for `python -m ticketdepot --data`
"""

from __future__ import annotations

import base64
import sys
from datetime import datetime, timedelta
from pathlib import Path

from ticketdepot.delays import LegDelay

TESTDATEN = Path(__file__).parent.parent / "testdaten"
#: Answers already given, so the example shows every kind of card: claim, Vorrat, choice,
#: claimed, no claim. The rest stays open (question, waiting, nothing to do).
ANTWORTEN = {
    "900000000404": {"ridden": "ja"}, "900000000202": {"ridden": "nein"},
    "900000000303": {"ridden": "nein"}, "900000000707": {"ridden": "ja", "claim_status": "beantragt",
                                                         "claim_date": "2026-09-01"},
    "900000000909": {"ridden": "ja"},
}
#: Delay at the destination in minutes, per order number and journey (Hin, Rück).
MINUTEN = {
    "900000000101": (3,), "900000000202": (33,), "900000000303": (93,), "900000000404": (134,),
    "900000000707": (74,), "900000000808": (3, 63), "900000000909": (75,), "900000001010": (5,),
}


def fuellen(api) -> None:
    """Imports every test ticket into `api` and stores the delays above."""
    for pdf in sorted(TESTDATEN.glob("Ticket_*.pdf")):
        assert api.import_pdf(pdf.name, base64.b64encode(pdf.read_bytes()).decode())["ok"], pdf
    for j in api.overview()["journeys"]:
        minutes = MINUTEN.get(j["order_number"])
        if not minutes or j["idx"] >= len(minutes):
            continue
        delays = []
        for i, leg in enumerate(j["legs"]):
            planned = datetime.fromisoformat(leg["arrival"])
            late = minutes[j["idx"]] if i == len(j["legs"]) - 1 else 0
            delays.append(LegDelay(leg["train"], "ok", "monthly", arr_planned=planned.isoformat(),
                                   arr_actual=(planned + timedelta(minutes=late)).isoformat()))
        api._store.save_delays(j["id"], delays)
        if j["idx"] == 0 and j["order_number"] in ANTWORTEN:
            api.update(j["id"], ANTWORTEN[j["order_number"]])


if __name__ == "__main__":
    import os

    os.environ["TICKETDEPOT_DATA"] = str(Path(sys.argv[1]).resolve())
    from ticketdepot.api import Api

    fuellen(Api())
    print(f"Beispieldaten in {sys.argv[1]}")
