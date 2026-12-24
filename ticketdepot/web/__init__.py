"""The app's web server (FastAPI): pages rendered on the server in the gefuehl Shell
(web/shell.py, web/seiten.py), forms that change a journey (web/aktionen.py), and HTMX.

Checks on every request: web/sicherheit.py. Login on the home server: web/anmeldung.py.
Downloads: web/downloads.py. The share sheet upload: web/teilen.py. Mail and the iPhone
shortcut on the home server: web/postfach.py, web/eingang.py. Delays fetched in the
background: web/arbeiter.py. Starting and stopping: web/laufzeit.py.

Every route gets its Api and Arbeiter from `eintrag_fuer(request)` (below), never from
a closure: on the home server that is the signed-in person's own entry (web/nutzer.py).
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..api import Api, offen_zeile
from . import aktionen, anmeldung, downloads, kalenderabo, seiten, shell, sicherheit, teilen
from .arbeiter import Arbeiter
from .nutzer import Eintrag, Nutzer


def create_app(api: Api | None, *, token: str, port: int, hosts: tuple[str, ...] = (),
               quit_soon: Callable[[], None] = lambda: None, zugang=None,
               verspaetungen: bool = False, nutzer: Nutzer | None = None,
               mail_adresse: str | None = None) -> FastAPI:
    """Desktop app (`zugang` None): `api` is the one Api for everyone; `verspaetungen`
    fetches delays in the background (off in tests: no network).
    Home server (`zugang` a Zugang): `nutzer` is the register with one Api and Arbeiter
    per signed-in person, and `api` must be None. The register carries its own
    `verspaetungen` setting. `mail_adresse`: the mailbox of web/postfach.py, if mail is on."""
    hosted = zugang is not None
    if hosted and (nutzer is None or api is not None):
        raise ValueError("Gehostet: nutzer (das Register) und kein api.")
    if not hosted and (api is None or nutzer is not None):
        raise ValueError("Lokal: api und kein nutzer.")
    app = FastAPI(title="Ticketdepot", docs_url=None, redoc_url=None, openapi_url=None)
    if hosted:
        anmeldung.install(app, zugang)
    sicherheit.install(app, token=token, port=port, hosts=hosts,
                       ursprung_wege=sicherheit.PUSH_WEGE if hosted else (),
                       ohne_token=(anmeldung.EINGANG,) if hosted else ())  # added last: runs first

    if hosted:
        app.state.nutzer = nutzer
        eintrag_fuer = _eintrag_fuer(nutzer=nutzer, fest=None)
    else:
        app.state.arbeiter = arbeiter = Arbeiter(api.check, an=verspaetungen)
        eintrag_fuer = _eintrag_fuer(nutzer=None, fest=Eintrag(api=api, arbeiter=arbeiter))

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/api/ping")  # a second launch asks this to find the running app (__main__.py)
    def ping():
        # No data here: the home server has no shared Api to ask.
        return api.ping() if api is not None else {"app": "ticketdepot", "version": __version__}

    g = shell.gefuehl(hosted=hosted, token=token)

    @app.get("/manifest.json")  # the Launchpad on the home server reads this address
    def manifest_json():
        return JSONResponse(g.manifest(), media_type="application/manifest+json")

    if hosted:  # the push part (melden) is only on the home server, imported only here
        from . import melde
        melde.vorab(app, g)  # before shell.install: its worker and /statisch/melden come first
    shell.install(app, g)
    app.mount("/icons", StaticFiles(directory=shell.STATISCH / "icons"), name="icons")
    app.include_router(seiten.router(eintrag_fuer, g))
    app.include_router(aktionen.router(eintrag_fuer, g, quit_soon=quit_soon))
    app.include_router(downloads.router(eintrag_fuer))
    app.include_router(teilen.router(eintrag_fuer))
    if hosted:  # the desktop app has no calendar subscription, no push and no mail or key upload
        from . import eingang
        app.include_router(kalenderabo.router(eintrag_fuer, g, nutzer, zugang.config.public_url))
        app.include_router(melde.router(eintrag_fuer, g, nutzer, zugang))
        app.include_router(eingang.router(eintrag_fuer, g, nutzer, zugang.config.public_url, mail_adresse))
        zugang.launchpad_line(app, lambda user: _launchpad_zeile(nutzer, user.id))  # only with LAUNCHPAD_KEY
    return app


def _launchpad_zeile(nutzer: Nutzer, user_id: str) -> str | None:
    """The line of Offen for the Launchpad. Only reads: no folder for a person without
    tickets, no delay check."""
    ordner = nutzer.ordner_bestehend(user_id)
    if ordner is None or not (ordner / "ticketdepot.sqlite").is_file():
        return None
    return offen_zeile(nutzer.fuer(user_id).api.overview()["summary"])


def _eintrag_fuer(*, nutzer: Nutzer | None, fest: Eintrag | None) -> Callable[[Request], Eintrag]:
    """The one way a route gets its Api and Arbeiter. Home server: the signed-in person's
    entry, and a request without a user id (anmeldung.py sets it after the check) gets
    401, never a shared one. Desktop app: the one entry."""
    def eintrag_fuer(request: Request) -> Eintrag:
        if nutzer is None:
            return fest
        user_id = getattr(request.state, "user_id", None)
        if not user_id:
            raise HTTPException(401)
        return nutzer.fuer(user_id)

    return eintrag_fuer
