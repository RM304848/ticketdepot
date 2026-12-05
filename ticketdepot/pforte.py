"""The Pocket ID gate in front of ticketdepot on the home server.

Ticketdepot itself has no login: its small server only answers on this computer. On
the home server Caddy asks this gate before every request to the HTTPS address
(`forward_auth`), and the gate answers with zugang, the shared login building block of
the home apps (homeserver/docs/access.md):

- `GET /_pruefen`: 200 with a valid session of a person in `app-ticketdepot-user`.
  Otherwise, for a page (GET), a redirect to the Pocket ID login that comes back to
  the same page; for anything else 401, so the page's own fetch calls do not end up on
  the login page.
- `/auth/login`, `/auth/callback`, `/abmelden`: zugang's own routes. Caddy sends these
  paths straight here.

It runs as its own container from the same image (`python -m ticketdepot.pforte`),
needs TICKETDEPOT_LOGIN=pocket-id and the client settings, and keeps zugang's users and
sessions in `pforte.sqlite` in the data folder. FastAPI and zugang are only needed for
this module; the Mac and Windows app never imports it.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from zugang import StartupError, Zugang
from zugang.core import safe_next

APP = "ticketdepot"
DEFAULT_PORT = 8791


def create_app(*, daten: Path, env: Mapping[str, str] | None = None) -> tuple[FastAPI, Zugang]:
    env = os.environ if env is None else env
    z = Zugang(app=APP, roles=("user",), store=Path(daten) / "pforte.sqlite", env=env)
    if z.mode != "pocket-id":
        raise StartupError("Die Pforte gibt es nur mit Pocket ID: TICKETDEPOT_LOGIN=pocket-id "
                           "und die Einstellungen des Clients setzen.")
    app = FastAPI(title="Ticketdepot-Pforte", docs_url=None, redoc_url=None, openapi_url=None)
    z.install(app)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/_pruefen")
    def pruefen(request: Request):
        try:
            z.require(request)
        except HTTPException as e:
            if e.status_code != 303:
                raise
            if request.headers.get("x-forwarded-method", "GET").upper() != "GET":
                return Response(status_code=401)
            ziel = safe_next(request.headers.get("x-forwarded-uri"))
            return Response(status_code=303,
                            headers={"Location": f"/auth/login?next={quote(ziel)}"})
        return Response(status_code=200)

    return app, z


def main() -> None:
    import uvicorn

    host = os.environ.get("TICKETDEPOT_PFORTE_HOST", "0.0.0.0")
    port = int(os.environ.get("TICKETDEPOT_PFORTE_PORT", DEFAULT_PORT))
    daten = Path(os.environ.get("TICKETDEPOT_DATA", "."))
    try:
        app, z = create_app(daten=daten)
        z.check_startup(host)
    except StartupError as e:
        raise SystemExit(str(e)) from e
    uvicorn.run(app, host=host, port=port, proxy_headers=False)


if __name__ == "__main__":
    main()
