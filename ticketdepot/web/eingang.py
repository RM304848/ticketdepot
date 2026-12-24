"""Tickets zusenden auf dem Heimserver: die persönlichen Geheimnisse, die Seite /zusenden und
POST /eingang für den iPhone-Kurzbefehl. Die Mails holt web/postfach.py.

Je Person, wie beim Kalenderabo, im Nutzerordner und erst auf Wunsch:
- `mail.token`: das Geheimnis in ihrer Mail-Adresse `name+<geheimnis>@domain`. Im Klartext, weil
  die Seite die Adresse zeigt.
- `eingang.sha256`: nur der Hash des Schlüssels für POST /eingang; der Schlüssel wird einmal gezeigt.
Ein Geheimnis nennt keine Person: gesucht wird in allen Nutzerordnern, mit compare_digest.

POST /eingang ist ohne Anmeldung und ohne Seiten-Token erreichbar (anmeldung.py, sicherheit.py),
es zählt nur `Authorization: Bearer <schlüssel>`. Der Schlüssel wird vor dem Inhalt geprüft.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import tempfile
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from ..api import Api
from .nutzer import Eintrag, Nutzer
from .teilen import SHARE_LIMIT

MAIL_DATEI = "mail.token"
SCHLUESSEL_DATEI = "eingang.sha256"
STAND_DATEI = "mail.stand.json"
MAX_ANHAENGE = 10


def router(eintrag_fuer: Callable[[Request], Eintrag], g, nutzer: Nutzer, public_url: str,
           mail_adresse: str | None) -> APIRouter:
    """Hosted only (web/__init__.py). `mail_adresse`: the mailbox, or None: no mail."""
    r = APIRouter()
    ziel = public_url.rstrip("/") + "/eingang"

    def zusenden(request: Request, neuer_schluessel: str | None = None):
        ordner = eintrag_fuer(request).api.daten
        adresse = stand = None
        if mail_adresse:
            geheimnis = lesen(ordner, MAIL_DATEI)
            if geheimnis:
                name, domain = mail_adresse.split("@")
                adresse = f"{name}+{geheimnis}@{domain}"
                stand = _stand(ordner)
        return g.page(request, "zusenden.html", title="Tickets zusenden", active=None, back="/",
                      mail=bool(mail_adresse), adresse=adresse, stand=stand, ziel=ziel,
                      hat_schluessel=lesen(ordner, SCHLUESSEL_DATEI) is not None,
                      neuer_schluessel=neuer_schluessel)

    def zurueck() -> RedirectResponse:
        return RedirectResponse("/zusenden", status_code=303)

    @r.get("/zusenden")
    def seite(request: Request):
        return zusenden(request)

    if mail_adresse:
        @r.post("/zusenden/adresse/erneuern")
        def adresse_erneuern(request: Request):
            # hex: mail systems change upper and lower case
            schreiben(eintrag_fuer(request).api.daten, MAIL_DATEI, secrets.token_hex(16))
            return zurueck()

        @r.post("/zusenden/adresse/beenden")
        def adresse_beenden(request: Request):
            (eintrag_fuer(request).api.daten / MAIL_DATEI).unlink(missing_ok=True)
            return zurueck()

    @r.post("/zusenden/schluessel/erneuern")
    def schluessel_erneuern(request: Request):
        schluessel = secrets.token_urlsafe(32)
        schreiben(eintrag_fuer(request).api.daten, SCHLUESSEL_DATEI, _hash(schluessel))
        return zusenden(request, schluessel)  # not a redirect: shown this once

    @r.post("/zusenden/schluessel/beenden")
    def schluessel_beenden(request: Request):
        (eintrag_fuer(request).api.daten / SCHLUESSEL_DATEI).unlink(missing_ok=True)
        return zurueck()

    @r.post("/eingang")
    async def eingang(request: Request):
        art, _, schluessel = request.headers.get("authorization", "").partition(" ")
        wer = personen(nutzer, SCHLUESSEL_DATEI, _hash(schluessel.strip()))
        if art.lower() != "bearer" or not wer:
            return PlainTextResponse("Unauthorized", 401)
        laenge = request.headers.get("content-length")
        if laenge is None:  # without it the size is only known after reading everything
            return PlainTextResponse("Länge fehlt.", 411)
        if int(laenge) > SHARE_LIMIT:
            return PlainTextResponse("Zu groß.", 413)
        kein_pdf = "Keine PDF erhalten: Das Formularfeld muss „pdf“ heißen."
        if not request.headers.get("content-type", "").startswith("multipart/form-data"):
            return PlainTextResponse(kein_pdf, 415)
        teile = [t for t in (await request.form()).getlist("pdf") if isinstance(t, UploadFile)]
        if not teile:
            return PlainTextResponse(kein_pdf, 400)
        e = nutzer.fuer(wer[0])
        daten = [await t.read() for t in teile]
        zahlen = await run_in_threadpool(importiere, e.api, daten)
        pruefen(e, zahlen)
        return PlainTextResponse(satz(zahlen) + ".")

    return r


# ---------------------------------------------------------------- Import (auch für die Mails)


def importiere(api: Api, dateien: Iterable[bytes]) -> Counter:
    """Each PDF through the upload page's import (Api.import_bytes, duplicates included).
    Counts "neu", "bekannt" and "nicht" (no PDF, too big, too many, no ticket). OSError and
    sqlite3.Error are not the file's fault and are raised: the caller can try again."""
    zahlen = Counter()
    for nummer, daten in enumerate(dateien):
        if nummer >= MAX_ANHAENGE or len(daten) > SHARE_LIMIT or not daten.startswith(b"%PDF-"):
            zahlen["nicht"] += 1
            continue
        try:
            ergebnis = api.import_bytes("ticket.pdf", daten)
        except (OSError, sqlite3.Error):
            raise
        except Exception:  # a PDF the parser chokes on: the others still count
            ergebnis = {"ok": False}
        zahlen[("neu" if ergebnis["new"] else "bekannt") if ergebnis["ok"] else "nicht"] += 1
    return zahlen


def pruefen(e: Eintrag, zahlen: Counter) -> None:
    """Fetches the delays of what just came in, as after an upload."""
    if zahlen["neu"] or zahlen["bekannt"]:
        e.arbeiter.anstossen(e.api.due_checks())


def satz(zahlen: Counter) -> str:
    """"1 Ticket neu, 1 schon bekannt", without the full stop."""
    teile = []
    for art, text in (("neu", "neu"), ("bekannt", "schon bekannt")):
        if n := zahlen[art]:
            teile.append(f"{n} {text}" if teile else f"{n} Ticket{'s' if n > 1 else ''} {text}")
    if n := zahlen["nicht"]:
        teile.append(f"{n} PDF{'s' if n > 1 else ''} nicht gelesen")
    if n := zahlen["zu_gross"]:
        teile.append(f"{n} Mail{'s' if n > 1 else ''} zu groß")
    return ", ".join(teile) or "keine PDF"


# ---------------------------------------------------------------- Dateien im Nutzerordner


def personen(nutzer: Nutzer, datei: str, wert: str) -> list[str]:
    """The ids of the people whose file holds `wert`. Looks at everyone, in constant time each."""
    treffer = []
    for ordner in nutzer.ordner_alle():
        gespeichert = lesen(ordner, datei)
        if gespeichert is not None and secrets.compare_digest(gespeichert.encode(), wert.encode()):
            treffer.append(ordner.name)
    return treffer


def lesen(ordner: Path, datei: str) -> str | None:
    try:
        wert = (ordner / datei).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return wert or None


def schreiben(ordner: Path, datei: str, inhalt: str) -> None:
    """Writes with mode 0600 (mkstemp) and swaps it in at once."""
    fd, tmp = tempfile.mkstemp(dir=ordner, prefix=datei + ".")
    with os.fdopen(fd, "w", encoding="utf-8") as ziel:
        ziel.write(inhalt)
    os.replace(tmp, ordner / datei)


def _hash(schluessel: str) -> str:
    return hashlib.sha256(schluessel.encode()).hexdigest()


def _stand(ordner: Path) -> dict | None:
    try:
        return json.loads(lesen(ordner, STAND_DATEI) or "null")
    except ValueError:
        return None
