"""The calendar subscription on the home server: one address per person, no login needed.

`<nutzerordner>/kalender.token` holds the secret of the person's address
`/kalender/<user_id>/<geheimnis>.ics`. Nothing is created until the person switches it on
(POST /kalenderabo/erneuern); a new secret replaces the old one, so the old address dies,
and beenden removes the file. The address is public on purpose (a calendar app fetches it
without a login), so the public route is strict:
- the id must be a folder name and an existing folder (Nutzer.ordner_bestehend): nothing
  is created for an unknown or invalid id;
- the secret is compared with secrets.compare_digest; every failure is the same 404 as an
  unknown id;
- it does not start a delay check.
The management pages stay behind the login (anmeldung.py), not under /kalender/.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response

from .nutzer import Eintrag, Nutzer

DATEI = "kalender.token"
ICS = "text/calendar; charset=utf-8"


def router(eintrag_fuer: Callable[[Request], Eintrag], g, nutzer: Nutzer, public_url: str) -> APIRouter:
    """Hosted only (web/__init__.py). `public_url`: zugang's address of the app, the base of the links."""
    r = APIRouter()
    basis = public_url.rstrip("/")

    @r.api_route("/kalender/{user_id}/{geheimnis}.ics", methods=["GET", "HEAD"])
    def abo(user_id: str, geheimnis: str):
        ordner = nutzer.ordner_bestehend(user_id)
        gespeichert = _lesen(ordner) if ordner is not None else None
        if gespeichert is None or not secrets.compare_digest(gespeichert.encode(), geheimnis.encode()):
            return _nicht_gefunden()
        body = nutzer.fuer(user_id).api.calendar_abo()
        return Response(body, media_type=ICS, headers={"Cache-Control": "private, no-store"})

    @r.get("/kalenderabo")
    def seite(request: Request):
        e = eintrag_fuer(request)
        geheimnis = _lesen(e.api.daten)
        adresse = webcal = None
        if geheimnis:
            pfad = f"/kalender/{request.state.user_id}/{geheimnis}.ics"
            adresse = basis + pfad
            webcal = adresse.replace("https://", "webcal://", 1)
        return g.page(request, "kalenderabo.html", title="Kalender abonnieren", active=None, back="/",
                      adresse=adresse, webcal=webcal)

    @r.post("/kalenderabo/erneuern")
    def erneuern(request: Request):
        e = eintrag_fuer(request)
        _schreiben(e.api.daten, secrets.token_urlsafe(32))
        return RedirectResponse("/kalenderabo", status_code=303)

    @r.post("/kalenderabo/beenden")
    def beenden(request: Request):
        e = eintrag_fuer(request)
        (e.api.daten / DATEI).unlink(missing_ok=True)
        return RedirectResponse("/kalenderabo", status_code=303)

    return r


def _lesen(ordner: Path) -> str | None:
    try:
        wert = (ordner / DATEI).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return wert or None


def _schreiben(ordner: Path, geheimnis: str) -> None:
    """Writes the secret with mode 0600 and swaps it in at once: the old address stops working."""
    tmp = ordner / (DATEI + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as datei:
        datei.write(geheimnis)
    os.replace(tmp, ordner / DATEI)


def _nicht_gefunden() -> Response:
    return PlainTextResponse("Not Found", 404)
