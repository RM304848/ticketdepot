"""The login on the home server: zugang with Pocket ID, inside the app.

There are two modes and no third (docs/neubau-plan.md, section 3):
- standalone (the Mac and Windows download): no login, only 127.0.0.1. zugang is not
  imported and not packaged.
- hosted (TICKETDEPOT_LOGIN=pocket-id): every request needs a Pocket ID session of a
  person in `app-ticketdepot-user`, except the few public paths below. zugang keeps its
  users and sessions in `zugang.sqlite` in the data folder.

Without a session a page (GET) is sent to the Pocket ID login and back to the same page;
anything else gets 401, so the page's own calls and a share upload do not end up on the
login page. HTMX gets the 401 with HX-Redirect to the login, back to the page it came from.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse

APP = "ticketdepot"

#: Reachable without a login: the health check, and what the Launchpad and the phone's
#: installer fetch before anyone is signed in. Nothing here holds a ticket.
PUBLIC_PATHS = ("/healthz", "/api/ping", "/manifest.json", "/manifest.webmanifest", "/sw.js",
                "/gefuehl/offline")
PUBLIC_PREFIXES = ("/icons/", "/auth/", "/gefuehl/static/", "/statisch/", "/kalender/")


#: The one write without a login: the iPhone shortcut, which has its own key (web/eingang.py).
EINGANG = "/eingang"


#: The Launchpad's line (zugang, only with LAUNCHPAD_KEY): it checks its own key. GET only.
LAUNCHPAD = "/launchpad/zeile"


def hosted(env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return env.get("TICKETDEPOT_LOGIN", "").strip() == "pocket-id"


def zugang(daten: Path, env: Mapping[str, str] | None = None):
    """The Zugang for hosted mode. Raises zugang.StartupError when a setting is missing."""
    from zugang import Zugang  # only on the home server; the desktop app never has it

    return Zugang(app=APP, roles=("user",), store=Path(daten) / "zugang.sqlite",
                  env=os.environ if env is None else env)


def is_public(path: str, method: str = "GET") -> bool:
    if path == EINGANG:
        return method == "POST"
    if path == LAUNCHPAD:
        return method == "GET"
    return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)


def install(app: FastAPI, z) -> None:
    """zugang's routes (/auth/login, /auth/callback, /abmelden) and the gate in front of
    everything else. Call before sicherheit.install, so the Host check runs first."""
    from zugang.core import safe_next

    @app.middleware("http")
    async def anmeldung(request: Request, call_next):
        if is_public(request.url.path, request.method):
            return await call_next(request)
        try:
            identity = z.require(request)
        except HTTPException as e:
            if e.status_code != 303:
                raise
            htmx = bool(request.headers.get("hx-request"))
            page = urlsplit(request.headers.get("hx-current-url", "/")) if htmx else request.url
            target = page.path + (f"?{page.query}" if page.query else "")
            login = f"/auth/login?next={quote(safe_next(target))}"
            if htmx:  # back to the page the HTMX request came from
                return PlainTextResponse("Nicht angemeldet.", 401, headers={"HX-Redirect": login})
            if request.method != "GET":
                return PlainTextResponse("Nicht angemeldet.", 401)
            return RedirectResponse(login, status_code=303)
        # Only after the check passed: web/__init__.py picks the person's data by this id.
        request.state.user_id = identity.user_id
        return await call_next(request)

    z.install(app)
