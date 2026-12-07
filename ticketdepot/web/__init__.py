"""The app's web server (FastAPI). The new pages (web/seiten.py, gefuehl Shell, see
web/shell.py) grow next to the old one-page UI in ticketdepot/ui/, which is still served
at / together with POST /api/<method> for it; both go in step 7 of docs/neubau-plan.md.

Checks on every request: web/sicherheit.py. Login on the home server: web/anmeldung.py.
Downloads: web/downloads.py. What the forms of the pages change: web/aktionen.py. The share sheet upload: web/teilen.py. Starting and
stopping: web/laufzeit.py.
"""

from __future__ import annotations

import json
import mimetypes
import sys
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, Response
from starlette.concurrency import run_in_threadpool

from .. import __version__
from ..api import Api
from . import aktionen, anmeldung, downloads, seiten, shell, sicherheit, teilen

#: Api methods the old UI must not call through POST /api/<method> (served by GET instead).
NOT_CALLABLE = ("ticket_pdf", "proof", "calendar", "evidence_image")
#: Only make sense on the computer the app runs on: not on the home server.
DESKTOP_ONLY = ("quit", "import_downloads")


def ui_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent.parent))  # PyInstaller unpacks here
    return base / "ticketdepot" / "ui"


def create_app(api: Api, *, token: str, port: int, hosts: tuple[str, ...] = (),
               quit_soon: Callable[[], None] = lambda: None, zugang=None) -> FastAPI:
    """`zugang`: a Zugang for the home server (hosted), or None for the desktop app."""
    hosted = zugang is not None
    app = FastAPI(title="Ticketdepot", docs_url=None, redoc_url=None, openapi_url=None)
    if hosted:
        anmeldung.install(app, zugang)
    sicherheit.install(app, token=token, port=port, hosts=hosts)  # added last: runs first

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/api/ping")
    def ping():
        return api.ping()

    g = shell.gefuehl(hosted=hosted, token=token)
    shell.install(app, g, alter_worker=ui_dir() / "sw.js")
    app.include_router(seiten.router(api, g))
    app.include_router(aktionen.router(api, g))
    app.include_router(downloads.router(api))
    app.include_router(teilen.router(api))

    @app.post("/api/{method}")
    async def call(method: str, request: Request):
        if hosted and method in DESKTOP_ONLY:
            return PlainTextResponse("Not Found", 404)
        if method == "quit":  # "Beenden" in the page footer
            quit_soon()
            return _json(True)
        if method.startswith("_") or method in NOT_CALLABLE or not callable(getattr(api, method, None)):
            return PlainTextResponse("Not Found", 404)
        args = json.loads(await request.body() or b"[]")
        try:
            result, status = await run_in_threadpool(getattr(api, method), *args), 200
        except Exception as e:  # surfaced in the UI
            result, status = {"error": f"{type(e).__name__}: {e}"}, 500
        return _json(result, status)

    @app.get("/{name:path}")
    def ui(name: str):
        name = name or "index.html"
        root = ui_dir().resolve()
        file = (root / name).resolve()
        if root not in file.parents or not file.is_file():
            return PlainTextResponse("Not Found", 404)
        body = file.read_bytes()
        if name == "index.html":
            body = body.replace(b"{{TOKEN}}", token.encode()).replace(b"{{VERSION}}", __version__.encode())
            body = body.replace(b"{{NUR_DESKTOP}}", b"hidden" if hosted else b"")
            body = body.replace(b"{{DATEN_ORT}}", (
                "Auf deinem Heimserver – deine Daten bleiben dort." if hosted else
                "Lokale App – deine Daten bleiben auf diesem Rechner.").encode())
        return Response(body, media_type=mimetypes.guess_type(file.name)[0] or "application/octet-stream")

    return app


def _json(value, status: int = 200) -> Response:
    return Response(json.dumps(value), status_code=status, media_type="application/json")
