"""gefuehl in ticketdepot: the Shell with its four sections, the manifest (with the
Android share target), the colour-mode cookie, the service worker and offline page of
gefuehl, and the date and money formats every page uses (TT.MM.JJJJ, 12,35 €).
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from gefuehl import Gefuehl, Section

from .. import __version__, rules
from ..api import offen_zeile

PACKAGE = Path(__file__).parent
STATISCH = PACKAGE / "statisch"
SECTIONS = [
    Section("offen", "Offen", "/", "heute"),
    Section("vorrat", "Vorrat", "/vorrat", "karte"),
    Section("beantragt", "Beantragt", "/beantragt", "geld"),
    Section("alle", "Alle", "/alle", "liste"),
]
WOCHENTAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


class TicketdepotGefuehl(Gefuehl):
    def manifest(self) -> dict:
        """gefuehl's manifest, plus the Android share target (gefuehl 0.11.0 has no setting
        for it): PDFs shared to the installed app arrive as POST /teilen."""
        m = super().manifest()
        m["share_target"] = {
            "action": "/teilen", "method": "POST", "enctype": "multipart/form-data",
            "params": {"files": [{"name": "pdf", "accept": ["application/pdf", ".pdf"]}]},
        }
        return m


def gefuehl(*, hosted: bool, token: str) -> TicketdepotGefuehl:
    """`token`: the per-launch token, as the hidden field `_token` in every form (sicherheit.py)."""
    g = TicketdepotGefuehl(
        app="ticketdepot", name="Ticketdepot", hosted=hosted, sections=SECTIONS,
        description="Bahntickets sammeln, Verspätungen prüfen, Entschädigung beantragen.",
        icons=[
            {"src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"},
        ],
        shortcuts=[{"name": "Offen", "url": "/"}, {"name": "Vorrat", "url": "/vorrat"},
                   {"name": "Alle Fahrten", "url": "/alle"}, {"name": "Tickets hinzufügen", "url": "/import"}],
        templates_dir=PACKAGE / "templates",
    )
    g.env.filters.update(datum=datum, tag=tag, uhrzeit=uhrzeit, eur=eur, offen_zeile=offen_zeile)
    g.env.globals.update(td_token=token, regeln=rules.config(), desktop=not hosted, version=__version__,
                         td_css_url=_versioniert("ticketdepot.css"), td_htmx_url=_versioniert("htmx.min.js"),
                         td_js_url=_versioniert("ticketdepot.js"))
    return g


def _versioniert(name: str) -> str:
    return f"/statisch/{name}?v={hashlib.sha256((STATISCH / name).read_bytes()).hexdigest()[:8]}"


def install(app: FastAPI, g: Gefuehl) -> None:
    g.install(app)
    app.mount("/statisch", StaticFiles(directory=STATISCH), name="statisch")


# ---------------------------------------------------------------- formats


def _zeit(wert: str | date | datetime) -> datetime:
    if isinstance(wert, datetime):
        return wert
    if isinstance(wert, date):
        return datetime(wert.year, wert.month, wert.day)
    return datetime.fromisoformat(wert)


def datum(wert) -> str:
    """14.08.2026"""
    return f"{_zeit(wert):%d.%m.%Y}" if wert else ""


def tag(wert) -> str:
    """Fr, 14.08.2026"""
    if not wert:
        return ""
    t = _zeit(wert)
    return f"{WOCHENTAGE[t.weekday()]}, {t:%d.%m.%Y}"


def uhrzeit(wert) -> str:
    """14:05"""
    return f"{_zeit(wert):%H:%M}" if wert else ""



def eur(wert) -> str:
    """12,35 €"""
    return f"{wert:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".") if wert is not None else ""
