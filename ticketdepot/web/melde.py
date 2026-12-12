"""Push-Mitteilungen auf dem Heimserver (nur gehostet): „Anspruch gefunden“ und „Bist du gefahren?“.

Die Mechanik liegt in der Bibliothek `melden` (Schluessel, Abos, Senden, der Block, der Teil des
Service Workers). Hier steht, was nur Ticketdepot weiss:

- Daten je Person: `<nutzerordner>/push.sqlite` mit der Tabelle der Abos (`melden`) und `gemeldet`,
  damit eine Frage oder ein Anspruch nur einmal kommt. Schluessel: `<data>/vapid.json`.
- Wege: `/push/*` (der Router von `melden`), `/mitteilungen` (die Seite mit dem Block) und
  `/sw.js` mit dem Push-Teil. Alles nur mit Anmeldung, bis auf das Skript und den Worker.
- Der taegliche Lauf (`Taeglich`, Daemon-Thread aus web/laufzeit.py): je Person mit Abo die
  Verspaetungen holen, dann die neuen Fragen und Anspruche in EINER Mitteilung schicken.
  Erst nach dem Senden an mindestens ein Geraet wird der Eintrag in `gemeldet` geschrieben;
  schlaegt es fehl, kommt es beim naechsten Lauf wieder.

Keine Auftragsnummer im Text, keine Inhalte im Protokoll. Ablaufdaten werden nicht gepusht
(das Kalenderabo zeigt sie). `melden` wird nur importiert, wenn der Server gehostet laeuft.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from gefuehl import pwa
from gefuehl.shell import OFFLINE_URL
from jinja2 import FileSystemLoader
from melden import STATISCH as MELDEN_STATISCH
from melden import VORLAGEN as MELDEN_VORLAGEN
from melden import abos, sw_push_text, texte
from melden.router import router as melden_router
from melden.schluessel import kontakt, sicherstellen
from melden.senden import senden

from .nutzer import Eintrag, Nutzer
from .shell import TicketdepotGefuehl, eur
from .sicherheit import StartRefused

log = logging.getLogger(__name__)

DATEI = "push.sqlite"  # im Nutzerordner der Person
SCHLUESSEL = "vapid.json"  # im Datenordner, Modus 0600 (melden.schluessel)
PFAD = "/push"  # die Wege des Routers von melden
ZEITZONE = ZoneInfo("Europe/Berlin")
STANDARD_ZEIT = "09:00"
#: Wie lange ein Lauf auf die Verspaetungen einer Person wartet (20 bis 60 s je Fahrt).
WARTEN_VERSPAETUNGEN = 900.0
#: Wie lange das Beenden auf einen laufenden Lauf wartet.
WARTEN_BEENDEN = 5.0

GEMELDET_SQL = "CREATE TABLE IF NOT EXISTS gemeldet (kennung TEXT PRIMARY KEY, am TEXT NOT NULL)"
TESTNUTZLAST = {"titel": "Test", "text": "So sieht eine Mitteilung von Ticketdepot aus.",
                "url": "/"}
TEXTE = texte.mit({
    "erklaerung": "Auf diesem Gerät kommt eine Mitteilung, wenn ein Anspruch bereitliegt "
                  "oder eine Fahrt wissen will, ob du gefahren bist.",
    "knopf_an": "Mitteilungen einschalten",
    "knopf_aus": "Ausschalten",
    "knopf_test": "Test senden",
})


def _kennung(pfad: Path) -> str:
    return hashlib.sha256(pfad.read_bytes()).hexdigest()[:8]


SKRIPT = f"/statisch/melden/melden.js?v={_kennung(MELDEN_STATISCH / 'melden.js')}"


def _verbindung(ordner: Path) -> sqlite3.Connection:
    """Die Datenbank der Person; die Tabellen fehlen beim ersten Mal und werden angelegt."""
    con = sqlite3.connect(ordner / DATEI, timeout=10)
    con.execute(GEMELDET_SQL)
    con.commit()
    abos.anlegen_tabelle(con)
    return con


def kontakt_ermitteln(oeffentliche_url: str) -> str:
    """Der `sub`: TICKETDEPOT_PUSH_KONTAKT, sonst die oeffentliche Adresse (https)."""
    return kontakt(umgebung=os.environ.get("TICKETDEPOT_PUSH_KONTAKT"),
                   oeffentliche_url=oeffentliche_url)


def vorab(app, g: TicketdepotGefuehl) -> None:
    """Vor der Shell aufrufen (web/__init__.py): der Worker mit dem Push-Teil, die Dateien von
    `melden` unter /statisch/melden (vor dem Ordner /statisch der Shell) und die Vorlage."""
    g.env.loader.loaders.append(FileSystemLoader(str(MELDEN_VORLAGEN)))  # melden_block.html
    app.mount("/statisch/melden", StaticFiles(directory=MELDEN_STATISCH), name="melden")

    @app.get("/sw.js")  # ersetzt den Worker der Shell: dessen Offline-Teil bleibt drin
    def service_worker():
        js = pwa.service_worker(app=g.app, pages=g.cache_pages,
                                offline_url=g.zu(OFFLINE_URL)) + "\n" + sw_push_text()
        return Response(js, media_type="text/javascript", headers={
            "Service-Worker-Allowed": g.zu("/"), "Cache-Control": "no-cache"})


def router(eintrag_fuer: Callable[[Request], Eintrag], g: TicketdepotGefuehl, nutzer: Nutzer,
           zugang) -> APIRouter:
    """Hosted only. Die Abos gehoeren der angemeldeten Person und liegen in ihrem Ordner."""
    r = APIRouter()
    oeffentlich = zugang.config.public_url
    r.include_router(melden_router(
        verbindung=lambda request: _verbindung(eintrag_fuer(request).api.daten),
        besitzer=lambda request: getattr(request.state, "user_id", None),
        testnutzlast=lambda: TESTNUTZLAST,
        schluessel_pfad=lambda: nutzer.basis / SCHLUESSEL,
        kontakt=lambda: kontakt_ermitteln(oeffentlich),
        praefix=PFAD,
    ))

    @r.get("/mitteilungen")
    def seite(request: Request):
        eintrag_fuer(request)
        return g.page(request, "mitteilungen.html", title="Mitteilungen", active=None, back="/",
                      texte=TEXTE, praefix=PFAD, skript=SKRIPT)

    return r


# ---------------------------------------------------------------- der tägliche Lauf


def tagesrunde(nutzer: Nutzer, oeffentliche_url: str) -> int:
    """Ein Lauf fuer alle Personen mit mindestens einem Abo. Gibt zurueck, wie vielen Personen
    etwas gesendet wurde. Ein Fehler bei einer Person stoppt die anderen nicht."""
    gesendet = 0
    for eintrag in nutzer.vorhandene_oeffnen():
        ordner = eintrag.api.daten
        if not (ordner / DATEI).is_file():
            continue  # keine Abos angelegt: nichts zu tun, nichts anlegen
        try:
            gesendet += _person(eintrag, nutzer.basis, oeffentliche_url)
        except Exception as fehler:  # nur die Art: die Meldung kann Teile des Textes enthalten
            log.warning("Mitteilungen fuer eine Person nicht bearbeitet (%s).",
                        type(fehler).__name__)
    return gesendet


def _person(eintrag: Eintrag, basis: Path, oeffentliche_url: str) -> int:
    ordner = eintrag.api.daten
    wer = ordner.name  # der Besitzer der Abos ist die Nutzer-ID, also der Ordnername
    with closing(_verbindung(ordner)) as con:
        if abos.zaehlen(con, wer) == 0:
            return 0
        eintrag.arbeiter.anstossen(eintrag.api.due_checks())
        eintrag.arbeiter.warten(WARTEN_VERSPAETUNGEN)
        neu = _neue(eintrag.api.overview()["journeys"], con)
        if not neu:
            return 0
        schluessel = sicherstellen(basis / SCHLUESSEL)
        absender = kontakt_ermitteln(oeffentliche_url)
        nutzlast = _nutzlast(neu)
        # Jedes Geraet einzeln; ein toter Endpunkt loescht melden selbst. Gesendet ist, was ein
        # Geraet angenommen hat.
        angenommen = sum(senden(con, abo, nutzlast, schluessel=schluessel, kontakt=absender)
                         for abo in abos.abos(con, wer))
        if angenommen == 0:
            return 0  # nichts gemerkt: der naechste Lauf versucht es wieder
        jetzt = datetime.now(ZEITZONE).isoformat(timespec="seconds")
        con.executemany("INSERT OR IGNORE INTO gemeldet (kennung, am) VALUES (?, ?)",
                        [(kennung, jetzt) for kennung, _ in neu])
        con.commit()
        return 1


def _neue(fahrten: list[dict], con: sqlite3.Connection) -> list[tuple[str, dict]]:
    """Die Fahrten mit einer Frage („ask“) oder einem Anspruch („claim“), die noch nicht gemeldet
    sind, mit ihrer Kennung. Die Auftragsnummer steckt nur in der Kennung, nie im Text."""
    schon = {zeile[0] for zeile in con.execute("SELECT kennung FROM gemeldet")}
    neu = []
    for fahrt in fahrten:
        zustand = fahrt["verdict"]["state"]
        if zustand not in ("ask", "claim"):
            continue
        anlass = "frage" if zustand == "ask" else "anspruch"
        kennung = f"{fahrt['order_number']}|{fahrt['idx']}|{anlass}"
        if kennung not in schon:
            neu.append((kennung, fahrt))
    return neu


def _nutzlast(neu: list[tuple[str, dict]]) -> dict:
    """Alles Neue einer Person in einer Mitteilung. Eine Fahrt: ihre Seite, sonst die Startseite."""
    fragen = [fahrt for _, fahrt in neu if fahrt["verdict"]["state"] == "ask"]
    ansprueche = [fahrt for _, fahrt in neu if fahrt["verdict"]["state"] == "claim"]
    if fragen and not ansprueche:
        titel = "Bist du gefahren?"
    elif ansprueche and not fragen:
        titel = ("Anspruch gefunden" if len(ansprueche) == 1
                 else f"{len(ansprueche)} Ansprüche gefunden")
    else:
        titel = "Neu in Ticketdepot"
    zeilen = [f"{_strecke(f)}: {_anspruch(f)}" for f in ansprueche]
    zeilen += [_strecke(f) for f in fragen]
    url = f"/fahrt/{neu[0][1]['id']}" if len(neu) == 1 else "/"
    return {"titel": titel, "text": "\n".join(zeilen), "url": url}


def _strecke(fahrt: dict) -> str:
    return f"{fahrt['origin']} – {fahrt['destination']}"


def _anspruch(fahrt: dict) -> str:
    art = {"entschaedigung": "Entschädigung", "erstattung": "Erstattung"}.get(
        fahrt["verdict"].get("claim_kind"), "Anspruch")
    betrag = fahrt["verdict"].get("amount_eur")
    return f"{art} {eur(betrag)}" if betrag is not None else art


def _uhrzeit(text: str) -> time:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text.strip())
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise StartRefused("TICKETDEPOT_PUSH_ZEIT ist keine Uhrzeit im Format HH:MM.")
    return time(int(m[1]), int(m[2]))


class Taeglich:
    """Der Lauf jeden Tag zur Uhrzeit (TICKETDEPOT_PUSH_ZEIT, Standard 09:00, Europe/Berlin).

    Ist die Uhrzeit beim Start schon vorbei, laeuft er einmal sofort. Der Daemon-Thread endet mit
    `beenden()`; ein laufender Lauf wird zu Ende gebracht, danach kommt keiner mehr.
    """

    def __init__(self, nutzer: Nutzer, oeffentliche_url: str, *, zeit: str | None = None,
                 jetzt: Callable[[], datetime] | None = None):
        self._nutzer = nutzer
        self._oeffentliche_url = oeffentliche_url
        self._zeit = _uhrzeit(zeit or os.environ.get("TICKETDEPOT_PUSH_ZEIT") or STANDARD_ZEIT)
        self._jetzt = jetzt or (lambda: datetime.now(ZEITZONE))
        self._ende = threading.Event()
        self._thread: threading.Thread | None = None

    def starten(self) -> None:
        self._thread = threading.Thread(target=self._schleife, name="mitteilungen", daemon=True)
        self._thread.start()

    def beenden(self) -> None:
        self._ende.set()
        if self._thread is not None:
            self._thread.join(WARTEN_BEENDEN)

    def _schleife(self) -> None:
        jetzt = self._jetzt()
        geplant = jetzt.replace(hour=self._zeit.hour, minute=self._zeit.minute, second=0,
                                microsecond=0)
        if jetzt >= geplant:  # heute schon vorbei: einmal nachholen (ein Doppel-Lauf sendet nichts)
            self._runde()
            geplant += timedelta(days=1)
        while True:
            warten = geplant.timestamp() - self._jetzt().timestamp()
            if self._ende.wait(max(warten, 0.0)):
                return
            self._runde()
            geplant += timedelta(days=1)

    def _runde(self) -> None:
        try:
            gesendet = tagesrunde(self._nutzer, self._oeffentliche_url)
        except Exception as fehler:
            log.warning("Mitteilungen: Lauf abgebrochen (%s).", type(fehler).__name__)
            return
        log.info("Mitteilungen: Lauf beendet, %d Personen benachrichtigt.", gesendet)
