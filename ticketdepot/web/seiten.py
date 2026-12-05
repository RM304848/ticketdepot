"""The pages, rendered on the server in the gefuehl Shell (docs/neubau-plan.md, section 4).

Step 3: "Alle", read only. Every filter is part of the address, so a filter is a plain
link and the page works without JavaScript.
"""

from __future__ import annotations

import re
from urllib.parse import urlencode

from fastapi import APIRouter, Request

from ..api import Api
from .shell import TicketdepotGefuehl

FILTER = ("q", "ergebnis", "band", "frist", "anstehend")


def router(api: Api, g: TicketdepotGefuehl) -> APIRouter:
    r = APIRouter()

    @r.get("/alle")
    def alle(request: Request):
        data = api.overview()
        cfg = data["config"]
        wahl = _wahl(request, cfg)
        fahrten = [j for j in data["journeys"] if _passt(j, wahl)]
        titel = _titel(wahl, cfg)
        return g.page(request, "alle.html", title=titel, active="alle",
                      fahrten=fahrten, anzahl=len(data["journeys"]), wahl=wahl,
                      gruppen=_gruppen(data["journeys"], wahl, cfg))

    return r


def _wahl(request: Request, cfg: dict) -> dict:
    """The filters in the address; unknown values are dropped."""
    p = request.query_params
    return {
        "q": p.get("q", "").strip(),
        "ergebnis": p.get("ergebnis") if p.get("ergebnis") in cfg["outcomes"] else "",
        "band": p.get("band") if p.get("band") in {b["key"] for b in cfg["bands"]} else "",
        "frist": "1" if p.get("frist") == "1" else "",
        "anstehend": "1" if p.get("anstehend") == "1" else "",
    }


def _fold(text: str | None) -> str:
    return re.sub(r"[^0-9a-zäöü]", "", (text or "").lower().replace("ß", "ss"))


def _passt(j: dict, wahl: dict, ohne: str = "") -> bool:
    v = j["verdict"]
    if wahl["q"] and ohne != "q":
        heu = "|".join(_fold(t) for t in (
            j["order_number"], j["notes"], j["origin"], j["destination"],
            *(x for leg in j["legs"] for x in (leg["train"], leg["origin"], leg["destination"]))))
        if _fold(wahl["q"]) not in heu:
            return False
    if wahl["ergebnis"] and ohne != "ergebnis" and wahl["ergebnis"] not in v["outcomes"]:
        return False
    if wahl["band"] and ohne != "band" and v["band"] != wahl["band"]:
        return False
    if wahl["frist"] and ohne != "frist" and not v["due_soon"]:
        return False
    if wahl["anstehend"] and ohne != "anstehend" and v["state"] != "future":
        return False
    return True


def _adresse(wahl: dict, **neu) -> str:
    werte = {k: v for k, v in {**wahl, **neu}.items() if v}
    return "/alle" + (f"?{urlencode(werte)}" if werte else "")


def _gruppen(fahrten: list[dict], wahl: dict, cfg: dict) -> list[tuple[str, list]]:
    """Filter groups as (label, [(text, href, active)]). A second click on an active
    option takes it back. Counts are within the other filters."""
    def option(feld, wert, text):
        n = sum(1 for j in fahrten if _passt(j, {**wahl, feld: wert}))
        aktiv = wahl[feld] == wert
        return (f"{text} ({n})", _adresse(wahl, **{feld: "" if aktiv else wert}), aktiv)

    return [
        ("Ergebnis", [option("ergebnis", k, label) for k, label in cfg["outcomes"].items()]),
        ("Verspätung am Ziel", [option("band", b["key"], b["label"].replace("≥ ", "ab "))
                                for b in cfg["bands"]]),
        ("Zeit", [option("frist", "1", "Bald fällig"), option("anstehend", "1", "Anstehend")]),
    ]


def _titel(wahl: dict, cfg: dict) -> str:
    teile = []
    if wahl["ergebnis"]:
        teile.append(cfg["outcomes"][wahl["ergebnis"]])
    if wahl["band"]:
        teile.append(next(b["label"] for b in cfg["bands"] if b["key"] == wahl["band"]).replace("≥ ", "ab "))
    if wahl["frist"]:
        teile.append("bald fällig")
    if wahl["anstehend"]:
        teile.append("anstehend")
    if wahl["q"]:
        teile.append(f"Suche „{wahl['q']}“")
    return "Alle Fahrten" + (f": {', '.join(teile)}" if teile else "")
