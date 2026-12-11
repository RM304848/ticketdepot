"""What the forms change (docs/neubau-plan.md, section 4.3): a journey, the import, the
delay checks, and on the desktop "Beenden".

Each route takes a plain form, calls the same Api method the old page calls, and answers:
- without JavaScript: 303 back to the page the form was on (the journey, or a list);
- with HTMX: the new card; on the journey page plus the details out of band, in a list
  plus its summary line (fahrt_antwort.html).
A value the form cannot send (an unknown answer, a broken date) is a 400. A picture the
Api refuses comes back as an error on the card.
The token in every form is checked before any route (sicherheit.py).
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from datetime import date, datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from .. import api as api_module
from .. import rules
from ..api import Api
from .nutzer import Eintrag
from .seiten import _fahrt, beantragt_daten, fahrt_kontext
from .shell import TicketdepotGefuehl

#: The fields of "Angaben" (and the arrival form); only those present in a form change.
#: Pages that show journeys as cards with their actions.
LISTEN = ("/", "/vorrat", "/beantragt")
ANGABEN = ("controlled", "claim_status", "claim_date", "claim_amount", "notes", "manual_arrival", "ridden")


def router(eintrag_fuer: Callable[[Request], Eintrag], g: TicketdepotGefuehl, *,
           quit_soon: Callable[[], None]) -> APIRouter:
    r = APIRouter()

    def antwort(request: Request, e: Eintrag, journey_id: int, aendern: Callable[[], object]) -> Response:
        _fahrt(e.api, journey_id)  # 404 before anything is changed
        fehler = None
        try:
            aendern()
        except ValueError as err:  # e.g. a picture MuPDF cannot read
            fehler = str(err)
        htmx = bool(request.headers.get("hx-request"))
        liste = _liste(request.headers.get("hx-current-url" if htmx else "referer"))
        if not htmx:
            if fehler:
                j = e.api.journey(journey_id)
                return g.page(request, "fahrt.html", title=f"{j['origin']} nach {j['destination']}",
                              active="alle", back="/alle", status_code=422, pruefung=e.arbeiter.status,
                              **fahrt_kontext(j, fehler))
            return RedirectResponse(liste or f"/fahrt/{journey_id}", status_code=303)
        seite = urlsplit(liste).path if liste else None
        zahlen = {"/": {"summe": e.api.overview()["summary"]}, "/beantragt": beantragt_daten(e.api)}.get(seite, {})
        return g.templates.TemplateResponse(request, "fahrt_antwort.html", {
            **fahrt_kontext(e.api.journey(journey_id), fehler), "liste": bool(liste), "seite": seite,
            "s": e.arbeiter.status(), **zahlen})

    async def formular(request: Request) -> dict:
        return {k: v for k, v in (await request.form()).items() if k != "_token"}

    def wert(form: dict, name: str, erlaubt) -> str:
        value = form.get(name)
        if not isinstance(value, str) or value not in erlaubt:
            raise HTTPException(400, f"{name}: unbekannter Wert")
        return value

    @r.post("/fahrt/{journey_id:int}/antwort")
    async def gefahren(request: Request, journey_id: int):
        e = eintrag_fuer(request)
        ridden = wert(await formular(request), "ridden", ("ja", "nein"))
        return await run_in_threadpool(antwort, request, e, journey_id,
                                       lambda: e.api.update(journey_id, {"ridden": ridden}))

    @r.post("/fahrt/{journey_id:int}/wahl")
    async def wahl(request: Request, journey_id: int):
        e = eintrag_fuer(request)
        choice = wert(await formular(request), "choice", ("erstattung", "vorrat"))
        return await run_in_threadpool(antwort, request, e, journey_id,
                                       lambda: e.api.update(journey_id, {"choice": choice}))

    @r.post("/fahrt/{journey_id:int}/meldung")
    async def meldung(request: Request, journey_id: int):
        e = eintrag_fuer(request)
        was = wert(await formular(request), "was", ("anschluss", "ausfall", "zugbindung", ""))
        return await run_in_threadpool(antwort, request, e, journey_id, lambda: e.api.report(journey_id, was))

    def ohne_felder(pfad: str, methode: Callable[[Api, int], object]) -> None:
        @r.post(f"/fahrt/{{journey_id:int}}/{pfad}", name=pfad)
        def route(request: Request, journey_id: int):
            e = eintrag_fuer(request)
            return antwort(request, e, journey_id, lambda: methode(e.api, journey_id))

    ohne_felder("vorrat", Api.to_vorrat)
    ohne_felder("antwort-zuruecksetzen", Api.reset_answer)
    ohne_felder("genutzt", Api.mark_used)
    ohne_felder("beantragt", Api.mark_claimed)
    ohne_felder("nachweis/entfernen", Api.remove_evidence)

    @r.post("/fahrt/{journey_id:int}/angaben")
    async def angaben(request: Request, journey_id: int):
        e = eintrag_fuer(request)
        fields = _angaben(await formular(request), _fahrt(e.api, journey_id))
        return await run_in_threadpool(antwort, request, e, journey_id, lambda: e.api.update(journey_id, fields))

    @r.post("/fahrt/{journey_id:int}/nachweis")
    async def nachweis(request: Request, journey_id: int):
        e = eintrag_fuer(request)
        bild = (await request.form()).get("bild")
        if not isinstance(bild, UploadFile):
            raise HTTPException(400, "bild fehlt")
        data = await bild.read(api_module.EVIDENCE_MAX_BYTES + 1)

        def speichern():
            if not data:
                raise ValueError("Kein Bild gewählt.")
            e.api.add_evidence(journey_id, base64.b64encode(data).decode())

        return await run_in_threadpool(antwort, request, e, journey_id, speichern)

    @r.post("/fahrt/{journey_id:int}/pruefen")
    def pruefen(request: Request, journey_id: int):
        e = eintrag_fuer(request)
        return antwort(request, e, journey_id, lambda: e.arbeiter.anstossen([journey_id]))

    @r.post("/pruefen")
    def alle_pruefen(request: Request):
        """"Alle prüfen": every journey whose delays are not final yet."""
        e = eintrag_fuer(request)
        e.arbeiter.anstossen(e.api.due_checks())
        return RedirectResponse(_liste(request.headers.get("referer")) or "/alle", status_code=303)

    @r.post("/import")
    async def importieren(request: Request):
        e = eintrag_fuer(request)
        ergebnisse = []
        for teil in (await request.form()).getlist("pdf"):
            if isinstance(teil, UploadFile) and teil.filename:
                data = await teil.read()
                ergebnisse.append(await run_in_threadpool(e.api.import_bytes, teil.filename, data))
        if not ergebnisse:
            ergebnisse = [{"ok": False, "message": "Keine Datei gewählt."}]
        return _nach_import(request, e, ergebnisse)

    def _nach_import(request: Request, e: Eintrag, ergebnisse: list[dict]) -> Response:
        if any(x["ok"] for x in ergebnisse):
            e.arbeiter.anstossen(e.api.due_checks())
        return g.page(request, "import.html", title="Tickets hinzufügen", active="offen", back="/",
                      ergebnisse=ergebnisse, status_code=200 if all(x["ok"] for x in ergebnisse) else 422)

    if not g.hosted:  # the computer the app runs on: its Downloads folder, and quitting it
        @r.post("/import/downloads")
        def aus_downloads(request: Request):
            e = eintrag_fuer(request)
            return _nach_import(request, e, [e.api.import_downloads()])

        @r.post("/beenden")
        def beenden(request: Request):
            quit_soon()
            return g.page(request, "beendet.html", title="Ticketdepot ist beendet", active=None)

    @r.post("/ticket/{order_number}/loeschen")
    def loeschen(request: Request, order_number: str):
        e = eintrag_fuer(request)
        if not any(j["order_number"] == order_number for j in e.api.overview()["journeys"]):
            raise HTTPException(404)
        e.api.delete_ticket(order_number)
        if request.headers.get("hx-request"):
            return Response(headers={"HX-Redirect": "/alle"})
        return RedirectResponse("/alle", status_code=303)

    return r


def _liste(adresse: str | None) -> str | None:
    """The list page a form was sent from (path and query), or None for the journey page."""
    teile = urlsplit(adresse or "")
    if teile.path not in LISTEN:
        return None
    return teile.path + (f"?{teile.query}" if teile.query else "")


def _angaben(form: dict, j: dict) -> dict:
    """The fields of the form, checked and in the shape the store keeps them."""
    fields = {k: v for k, v in form.items() if k in ANGABEN and isinstance(v, str)}
    try:
        if "controlled" in fields and fields["controlled"] not in rules.CONTROLLED:
            raise ValueError
        if "claim_status" in fields and fields["claim_status"] not in rules.CLAIM:
            raise ValueError
        if "ridden" in fields and fields["ridden"] not in ("ja", "nein"):
            raise ValueError
        if fields.get("claim_date"):
            date.fromisoformat(fields["claim_date"])
        if fields.get("manual_arrival"):
            fields["manual_arrival"] = datetime.fromisoformat(fields["manual_arrival"]).isoformat(timespec="minutes")
        if "claim_amount" in fields:
            betrag = fields["claim_amount"].strip()
            if "," in betrag:  # 1.234,50 the German way; 12.35 stays as typed
                betrag = betrag.replace(".", "").replace(",", ".")
            fields["claim_amount"] = round(float(betrag), 2) if betrag else ""
    except ValueError:
        raise HTTPException(400, "Angaben: ungültiger Wert") from None
    if fields.get("claim_status") and not fields.get("claim_date", j["claim_date"]):
        fields["claim_date"] = api_module._now().date().isoformat()  # as the old page did
    if "notes" in fields:
        fields["notes"] = fields["notes"].strip()
    return fields
