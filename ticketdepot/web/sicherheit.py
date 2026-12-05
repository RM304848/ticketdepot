"""Who may talk to the app, checked before every route.

Other websites open in the same browser can send requests to 127.0.0.1 too, so:
- every request must carry our own Host header (blocks DNS rebinding);
- every request that changes something (anything but GET/HEAD) must carry the
  per-launch token that only our page knows, and no foreign Origin.
The one exception is POST /teilen, the upload a phone's share sheet uses. The share
sheet cannot know the token, but it sends no Origin either, while a browser always names
the page a form comes from. So /teilen takes requests without an Origin, or from our own
page, and refuses any other site.

On the home server the same checks hold, with two more names (TICKETDEPOT_HOSTS):
the HTTPS address, where Caddy lets a request through only after the Pocket ID gate
(ticketdepot/pforte.py) said yes, and the service name the Launchpad uses for the
manifest. Listening on anything but 127.0.0.1 needs TICKETDEPOT_ONLY_THIS_COMPUTER=1,
set by compose together with a port published on 127.0.0.1 only.
"""

from __future__ import annotations

import os
import secrets

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse

LOOPBACK = {"127.0.0.1", "::1", "localhost"}
TOKEN_HEADER = "X-Ticketdepot-Token"
WITHOUT_TOKEN = ("/teilen",)


class StartRefused(Exception):
    """The server must not start like this. The text is for the person starting it."""


def extra_hosts() -> tuple[str, ...]:
    """Host headers accepted besides 127.0.0.1/localhost, e.g. `ticketdepot.example.de`."""
    raw = os.environ.get("TICKETDEPOT_HOSTS", "")
    return tuple(h.strip().lower() for h in raw.split(",") if h.strip())


def check_listen(host: str) -> None:
    """Ticketdepot has no login of its own: only this computer may reach it directly."""
    if host in LOOPBACK or os.environ.get("TICKETDEPOT_ONLY_THIS_COMPUTER", "").strip() == "1":
        return
    raise StartRefused(
        f"Ticketdepot hat keine eigene Anmeldung und läuft nur auf diesem Computer, soll aber "
        f"auf {host} hören. Auf 127.0.0.1 starten oder, im Container mit Port nur auf "
        f"127.0.0.1, TICKETDEPOT_ONLY_THIS_COMPUTER=1 setzen.")


def install(app: FastAPI, *, token: str, port: int, hosts: tuple[str, ...]) -> None:
    """Adds the checks above, and the headers every answer carries, to `app`."""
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
            if request.url.path not in WITHOUT_TOKEN and not secrets.compare_digest(
                    request.headers.get(TOKEN_HEADER, "").encode(), token.encode()):
                return PlainTextResponse("Forbidden", 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
