"""The pages, rendered on the server in the gefuehl Shell (docs/neubau-plan.md, section 4).

"Offen" (/): what needs doing, journeys of today on top, one summary line above.
"Alle": every filter is part of the address, so a filter is a plain link and the page
works without JavaScript; with HTMX a filter swaps only the list (alle_liste.html).
"Fahrt": one journey, with its actions (the forms post to web/aktionen.py).
"Antrag": what the DB claim form asks for, to copy over (api.claim_info).
"Vorrat" and "Beantragt": the journeys of one state, each as a card with its actions.
"Tickets hinzufügen" (/import), "Info", "Beenden" (desktop only): forms in aktionen.py.
"""

from __future__ import annotations

import re
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from collections.abc import Callable

from .. import api as api_module
from ..api import Api
from .nutzer import Eintrag
from .shell import TicketdepotGefuehl

FILTER = ("q", "ergebnis", "band", "frist", "anstehend")
#: On Offen: a question, a choice, a claim ready, an arrival missing, delays not in yet.
OFFEN = ("ask", "needs_arrival", "choose", "claim", "waiting")


def router(eintrag_fuer: Callable[[Request], Eintrag], g: TicketdepotGefuehl) -> APIRouter:
    r = APIRouter()

    @r.get("/")
    def offen(request: Request):
        e = eintrag_fuer(request)
        e.arbeiter.nachsehen(e.api.due_checks)
        data = e.api.overview()
        heute = _heute()
        unterwegs = [j for j in data["journeys"] if j["departure"][:10] == heute]
        rest = [j for j in data["journeys"] if j not in unterwegs
                and (j["verdict"]["state"] in OFFEN or j["verdict"]["due_soon"])]
        fahrten = unterwegs + rest
        geteilt = [z for z in request.query_params.get("geteilt", "").split("\n") if z.strip()]
        # the one filled button of the page: on the first card with a main action
        haupt = next((j["id"] for j in fahrten if j["verdict"]["state"] in ("claim", "reuse")), None)
        return g.page(request, "offen.html", title="Offen", active="offen", fahrten=fahrten, haupt=haupt,
                      anzahl=len(data["journeys"]), summe=data["summary"], heute=heute, geteilt=geteilt,
                      pruefung=e.arbeiter.status)

    @r.get("/import")
    def tickets_hinzufuegen(request: Request):
        eintrag_fuer(request)
        return g.page(request, "import.html", title="Tickets hinzufügen", active="offen", back="/",
                      ergebnisse=[])

    @r.get("/info")
    def info(request: Request):
        eintrag_fuer(request)
        return g.page(request, "info.html", title="Info und Quellen", active=None, back="/")

    if not g.hosted:
        @r.get("/beenden")
        def beenden(request: Request):
            return g.page(request, "beenden.html", title="Ticketdepot beenden?", active=None, back="/")

    @r.get("/pruefen/status")
    def pruefstatus(request: Request, runde: int = 0):
        """The status line, asked every 3 s while delays are fetched; when a round has
        finished since the page loaded, the page reloads to show the new delays."""
        status = eintrag_fuer(request).arbeiter.status()
        if not status["laeuft"] and status["runde"] > runde:
            return Response(headers={"HX-Refresh": "true"})
        return g.templates.TemplateResponse(request, "pruefung_teil.html", {"s": status})

    @r.get("/alle")
    def alle(request: Request):
        e = eintrag_fuer(request)
        data = e.api.overview()
        cfg = data["config"]
        wahl = _wahl(request, cfg)
        fahrten = [j for j in data["journeys"] if _passt(j, wahl)]
        kontext = dict(title=_titel(wahl, cfg), fahrten=fahrten, anzahl=len(data["journeys"]),
                       wahl=wahl, gruppen=_gruppen(data["journeys"], wahl, cfg),
                       aktive=sum(1 for k in FILTER if k != "q" and wahl[k]))
        if request.headers.get("hx-target") == "liste":  # a filter link: only the list
            return g.templates.TemplateResponse(request, "alle_teil.html", {**kontext, "filter_offen": True})
        return g.page(request, "alle.html", active="alle", filter_offen=False, pruefung=e.arbeiter.status,
                      **kontext)

    @r.get("/vorrat")
    def vorrat(request: Request):
        e = eintrag_fuer(request)
        alle = sorted((j for j in e.api.overview()["journeys"] if j["verdict"]["state"] == "reuse"),
                      key=lambda j: j["verdict"]["reuse_until"])
        von, nach = (request.query_params.get(k, "").strip() for k in ("von", "nach"))
        fahrten = [j for j in alle if _fold(j["origin"]).startswith(_fold(von))
                   and _fold(j["destination"]).startswith(_fold(nach))]
        strecke = " ".join(t for t in (f"von {von}" if von else "", f"nach {nach}" if nach else "") if t)
        return g.page(request, "vorrat.html", title="Vorrat" + (f": {strecke}" if strecke else ""),
                      active="vorrat", fahrten=fahrten, anzahl=len(alle), von=von, nach=nach,
                      heute=_heute())

    @r.get("/beantragt")
    def beantragt(request: Request):
        e = eintrag_fuer(request)
        return g.page(request, "beantragt.html", title="Beantragt", active="beantragt", **beantragt_daten(e.api))

    @r.get("/fahrt/{journey_id:int}")
    def fahrt(request: Request, journey_id: int):
        e = eintrag_fuer(request)
        j = _fahrt(e.api, journey_id)
        return g.page(request, "fahrt.html", title=f"{j['origin']} nach {j['destination']}",
                      active="alle", back="/alle", pruefung=e.arbeiter.status, **fahrt_kontext(j))

    @r.get("/fahrt/{journey_id:int}/antrag")
    def antrag(request: Request, journey_id: int):
        e = eintrag_fuer(request)
        j = _fahrt(e.api, journey_id)
        if not j["verdict"]["claim_kind"]:  # nothing to claim (any more): the journey itself
            return RedirectResponse(f"/fahrt/{journey_id}", status_code=303)
        info = e.api.claim_info(journey_id)
        art = "Entschädigung" if info["kind"] == "entschaedigung" else "Erstattung"
        return g.page(request, "antrag.html", title=f"{art} beantragen", active="alle",
                      back=f"/fahrt/{journey_id}", j=j, info=info)

    @r.get("/ticket/{order_number}/loeschen")
    def loeschen(request: Request, order_number: str):
        e = eintrag_fuer(request)
        fahrten = [j for j in e.api.overview()["journeys"] if j["order_number"] == order_number]
        if not fahrten:
            raise HTTPException(404)
        zurueck = f"/fahrt/{fahrten[0]['id']}"
        return g.page(request, "loeschen.html", title="Ticket löschen?", active="alle", back=zurueck,
                      auftrag=order_number, fahrten=fahrten, zurueck=zurueck)

    return r


def beantragt_daten(api: Api) -> dict:
    fahrten = sorted((j for j in api.overview()["journeys"] if j["verdict"]["state"] == "claimed"),
                     key=lambda j: j["claim_date"] or "")
    return {"fahrten": fahrten, "summe": sum(j["verdict"]["amount_eur"] or 0 for j in fahrten)}


def _fahrt(api: Api, journey_id: int) -> dict:
    try:
        return api.journey(journey_id)
    except KeyError:
        raise HTTPException(404) from None


def fahrt_kontext(j: dict, fehler: str | None = None) -> dict:
    """What fahrt.html and fahrt_antwort.html need besides the journey."""
    return {"j": j, "fehler": fehler, "reisetag": j["departure"][:10] == _heute()}


def _heute() -> str:
    return api_module._now().date().isoformat()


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
