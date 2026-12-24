"""Who may talk to the app, checked before every route.

Other websites open in the same browser can send requests to 127.0.0.1 too, so:
- every request must carry our own Host header (blocks DNS rebinding);
- every request that changes something (anything but GET/HEAD) must carry the
  per-launch token that only our page knows, and no foreign Origin. The old page sends
  the token as a header; the forms of the new pages as the hidden field `_token`
  (they work without JavaScript). After a restart the token is new: a page still
  open with HTMX gets HX-Refresh and reloads instead of failing silently.
Two exceptions need no token, only no foreign Origin:
- POST /teilen, the upload a phone's share sheet uses. The share sheet cannot know the
  token, but it sends no Origin either, while a browser always names the page a form
  comes from. So /teilen takes requests without an Origin, or from our own page.
- POST /gefuehl/praeferenz, gefuehl's colour-mode form, which carries no token. The
  most another site could do there is switch light and dark.
On the home server POST /eingang (the iPhone shortcut, web/eingang.py) needs no token either,
only no foreign Origin; it has its own key.
On the home server the two push writes (POST /push/abo, DELETE /push/abo, POST /push/test)
send no token either: melden.js sends them as a script. They need an own Origin instead
(`ursprung_wege`, see web/melde.py): a missing or foreign one is 403. Nothing else changes.

On the home server the same checks hold, with more names (TICKETDEPOT_HOSTS): the HTTPS
address and the service name the Launchpad uses for the manifest. There the app has a
login (web/anmeldung.py, TICKETDEPOT_LOGIN=pocket-id) and may listen on 0.0.0.0. Without
a login, listening on anything but 127.0.0.1 needs TICKETDEPOT_ONLY_THIS_COMPUTER=1.
"""

from __future__ import annotations

import os
import secrets

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse

LOOPBACK = {"127.0.0.1", "::1", "localhost"}
TOKEN_HEADER = "X-Ticketdepot-Token"
TOKEN_FIELD = "_token"
FORMS = ("application/x-www-form-urlencoded", "multipart/form-data")
WITHOUT_TOKEN = ("/teilen", "/gefuehl/praeferenz")
#: The push writes of the home server (web/melde.py): no token, but an own Origin is required.
PUSH_WEGE = ("/push/abo", "/push/test")


class StartRefused(Exception):
    """The server must not start like this. The text is for the person starting it."""


def extra_hosts() -> tuple[str, ...]:
    """Host headers accepted besides 127.0.0.1/localhost, e.g. `ticketdepot.example.de`."""
    raw = os.environ.get("TICKETDEPOT_HOSTS", "")
    return tuple(h.strip().lower() for h in raw.split(",") if h.strip())


def check_listen(host: str) -> None:
    """Without a login only this computer may reach the app (hosted mode checks its own)."""
    if host in LOOPBACK or os.environ.get("TICKETDEPOT_ONLY_THIS_COMPUTER", "").strip() == "1":
        return
    raise StartRefused(
        f"Ticketdepot hat keine eigene Anmeldung und läuft nur auf diesem Computer, soll aber "
        f"auf {host} hören. Auf 127.0.0.1 starten oder, im Container mit Port nur auf "
        f"127.0.0.1, TICKETDEPOT_ONLY_THIS_COMPUTER=1 setzen.")


def install(app: FastAPI, *, token: str, port: int, hosts: tuple[str, ...],
            ursprung_wege: tuple[str, ...] = (), ohne_token: tuple[str, ...] = ()) -> None:
    """Adds the checks above, and the headers every answer carries, to `app`.
    `ursprung_wege`: paths that take a write without the token, but only with an own Origin.
    `ohne_token`: more paths without token, like WITHOUT_TOKEN."""
    allowed_hosts = (f"127.0.0.1:{port}", f"localhost:{port}", *hosts)
    own_origins = (f"http://127.0.0.1:{port}", f"http://localhost:{port}",
                   *(f"https://{h}" for h in hosts if ":" not in h))

    @app.middleware("http")
    async def schutz(request: Request, call_next):
        if (request.headers.get("host") or "").lower() not in allowed_hosts:
            return PlainTextResponse("Forbidden", 403)
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if origin is not None and origin not in own_origins:
                return PlainTextResponse("Forbidden", 403)
            if request.url.path in ursprung_wege:
                if origin not in own_origins:  # no Origin at all, or a foreign one
                    return PlainTextResponse("Forbidden", 403)
            elif request.url.path not in (*WITHOUT_TOKEN, *ohne_token) and not secrets.compare_digest(
                    (await _token(request)).encode(), token.encode()):
                stale = {"HX-Refresh": "true"} if request.headers.get("hx-request") else None
                return PlainTextResponse("Forbidden", 403, headers=stale)
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-store")  # the calendar subscription sets its own
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


async def _token(request: Request) -> str:
    if TOKEN_HEADER in request.headers:
        return request.headers[TOKEN_HEADER]
    if not request.headers.get("content-type", "").startswith(FORMS):
        return ""
    await request.body()  # kept, so the route reads the same body again
    value = (await request.form()).get(TOKEN_FIELD)
    return value if isinstance(value, str) else ""
