"""The app's web server (FastAPI): pages rendered on the server in the gefuehl Shell
(web/shell.py, web/seiten.py), forms that change a journey (web/aktionen.py), and HTMX.

Checks on every request: web/sicherheit.py. Login on the home server: web/anmeldung.py.
Downloads: web/downloads.py. The share sheet upload: web/teilen.py. Delays fetched in the
background: web/arbeiter.py. Starting and stopping: web/laufzeit.py.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from ..api import Api
from . import aktionen, anmeldung, downloads, seiten, shell, sicherheit, teilen
from .arbeiter import Arbeiter


def create_app(api: Api, *, token: str, port: int, hosts: tuple[str, ...] = (),
               quit_soon: Callable[[], None] = lambda: None, zugang=None,
               verspaetungen: bool = False) -> FastAPI:
    """`zugang`: a Zugang for the home server (hosted), or None for the desktop app.
    `verspaetungen`: fetch delays in the background (off in tests: no network)."""
    hosted = zugang is not None
    app = FastAPI(title="Ticketdepot", docs_url=None, redoc_url=None, openapi_url=None)
    if hosted:
        anmeldung.install(app, zugang)
    sicherheit.install(app, token=token, port=port, hosts=hosts)  # added last: runs first
    app.state.arbeiter = arbeiter = Arbeiter(api.check, an=verspaetungen)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/api/ping")  # a second launch asks this to find the running app (__main__.py)
    def ping():
        return api.ping()

    g = shell.gefuehl(hosted=hosted, token=token)
    g.env.globals["pruefung"] = arbeiter.status

    @app.get("/manifest.json")  # the Launchpad on the home server reads this address
    def manifest_json():
        return JSONResponse(g.manifest(), media_type="application/manifest+json")

    shell.install(app, g)
    app.mount("/icons", StaticFiles(directory=shell.STATISCH / "icons"), name="icons")
    app.include_router(seiten.router(api, g, arbeiter))
    app.include_router(aktionen.router(api, g, arbeiter, quit_soon=quit_soon))
    app.include_router(downloads.router(api))
    app.include_router(teilen.router(api, arbeiter))
    return app
