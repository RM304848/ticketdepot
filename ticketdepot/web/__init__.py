"""The app's web server (FastAPI). Step 1 of docs/neubau-plan.md: it serves the old
one-page UI in ticketdepot/ui/ unchanged, and maps POST /api/<method> onto Api for it.
The new pages replace both in later steps.

Checks on every request: web/sicherheit.py. Downloads: web/downloads.py. The share
sheet upload: web/teilen.py. Starting and stopping: web/laufzeit.py.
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
from . import downloads, sicherheit, teilen

#: Api methods the old UI must not call through POST /api/<method> (served by GET instead).
NOT_CALLABLE = ("ticket_pdf", "proof", "calendar", "evidence_image")


def ui_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent.parent))  # PyInstaller unpacks here
    return base / "ticketdepot" / "ui"


def create_app(api: Api, *, token: str, port: int, hosts: tuple[str, ...] = (),
               quit_soon: Callable[[], None] = lambda: None) -> FastAPI:
    app = FastAPI(title="Ticketdepot", docs_url=None, redoc_url=None, openapi_url=None)
    sicherheit.install(app, token=token, port=port, hosts=hosts)

    @app.get("/api/ping")
    def ping():
        return api.ping()

    app.include_router(downloads.router(api))
    app.include_router(teilen.router(api))

    @app.post("/api/{method}")
    async def call(method: str, request: Request):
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
        return Response(body, media_type=mimetypes.guess_type(file.name)[0] or "application/octet-stream")

    return app


def _json(value, status: int = 200) -> Response:
    return Response(json.dumps(value), status_code=status, media_type="application/json")
