"""Serves the UI on 127.0.0.1, maps POST /api/<method> onto Api, and serves downloads.

Other websites open in the same browser can send requests to 127.0.0.1 too, so:
- every request must carry our own Host header (blocks DNS rebinding);
- every POST must carry the per-launch token that only our page knows, and no
  foreign Origin.
The one exception is POST /teilen, the upload a phone's share sheet uses (an iPhone
Shortcut; see README). A Shortcut cannot know the token, but it sends no Origin either,
while a browser always names the page a form comes from. So /teilen takes requests
without an Origin, or from our own page, and refuses any other site.

On the home server the same checks hold, with two more names (TICKETDEPOT_HOSTS):
the HTTPS address, where Caddy lets a request through only after the Pocket ID gate
(ticketdepot/pforte.py) said yes, and the service name the Launchpad uses for the
manifest. Listening on anything but 127.0.0.1 needs TICKETDEPOT_ONLY_THIS_COMPUTER=1,
set by compose together with a port published on 127.0.0.1 only.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

SHARE_LIMIT = 40 * 1024 * 1024  # a few ticket PDFs at once; refuse anything bigger unread

from . import __version__
from .api import Api


LOOPBACK = {"127.0.0.1", "::1", "localhost"}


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


def ui_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent))  # PyInstaller unpacks here
    return base / "ticketdepot" / "ui"


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, api: Api, port: int):
        self.api = api
        self.token = secrets.token_urlsafe(24)
        self.on_quit = self.shutdown  # the launcher replaces this to also stop the tray icon
        # In a container the server must listen on 0.0.0.0 (TICKETDEPOT_HOST); Docker
        # then publishes the port on 127.0.0.1 only. The Host check below is unchanged.
        host = os.environ.get("TICKETDEPOT_HOST", "127.0.0.1")
        check_listen(host)
        self.extra_hosts = extra_hosts()
        super().__init__((host, port), _Handler)

    def quit_soon(self) -> None:
        """Quit after the current response is out (shutdown() must not run on a request thread)."""
        threading.Timer(0.3, self.on_quit).start()

    @property
    def port(self) -> int:
        return self.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"


class _Handler(BaseHTTPRequestHandler):
    server: Server

    def do_GET(self):
        if not self._host_ok():
            return self.send_error(403)
        api, path = self.server.api, self.path.split("?")[0]
        if path == "/api/ping":
            return self._send(200, json.dumps(api.ping()).encode(), "application/json")
        if m := re.fullmatch(r"/ticket/(\d+)\.pdf", path):
            pdf = api.ticket_pdf(m[1])
            return self._send(200, pdf.read_bytes(), "application/pdf") if pdf else self.send_error(404)
        if m := re.fullmatch(r"/proof/(\d+)\.pdf", path):
            return self._download(_safe(api.proof, int(m[1])), "application/pdf")
        if m := re.fullmatch(r"/evidence/(\d+)\.jpg", path):
            image = api.evidence_image(int(m[1]))
            return self._send(200, image, "image/jpeg") if image else self.send_error(404)
        if m := re.fullmatch(r"/ics/(\d+)\.ics", path):
            return self._download(_safe(api.calendar, int(m[1])), "text/calendar; charset=utf-8")
        if path == "/ics/alle.ics":
            return self._download(api.calendar(), "text/calendar; charset=utf-8")
        name = path.lstrip("/") or "index.html"
        ui = ui_dir().resolve()
        file = (ui / name).resolve()
        if ui not in file.parents or not file.is_file():
            return self.send_error(404)
        body = file.read_bytes()
        if name == "index.html":
            body = body.replace(b"{{TOKEN}}", self.server.token.encode()).replace(b"{{VERSION}}", __version__.encode())
        self._send(200, body, mimetypes.guess_type(file.name)[0] or "application/octet-stream")

    def do_POST(self):
        if self.path.split("?")[0] == "/teilen":
            return self._share()
        origin = self.headers.get("Origin")
        if (
            not self._host_ok()
            or not secrets.compare_digest(self.headers.get("X-Ticketdepot-Token", ""), self.server.token)
            or (origin and origin not in self._own_origins())
        ):
            return self.send_error(403)
        method = self.path.removeprefix("/api/")
        if method == "quit":  # "Beenden" in the page footer
            self._send(200, b"true", "application/json")
            return self.server.quit_soon()
        api = self.server.api
        if method.startswith("_") or method in ("ticket_pdf", "proof", "calendar", "evidence_image") or not callable(getattr(api, method, None)):
            return self.send_error(404)
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"[]")
        try:
            result, status = getattr(api, method)(*args), 200
        except Exception as e:  # surfaced in the UI
            result, status = {"error": f"{type(e).__name__}: {e}"}, 500
        self._send(status, json.dumps(result).encode(), "application/json")

    def _share(self):
        """PDFs from a phone's share sheet: multipart/form-data, one or more files in "pdf".

        Answers in plain text for the Shortcut to show; a browser (Accept: text/html) is
        sent back to the list instead, with the result as a message.
        """
        origin = self.headers.get("Origin")
        if not self._host_ok() or (origin is not None and origin not in self._own_origins()):
            return self.send_error(403)
        length = int(self.headers.get("Content-Length") or 0)
        content_type = self.headers.get("Content-Type", "")
        if length > SHARE_LIMIT:
            return self.send_error(413)
        if not content_type.startswith("multipart/form-data"):
            return self.send_error(415)
        form = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {content_type}\r\n\r\n".encode() + self.rfile.read(length))
        messages = []
        for part in form.iter_parts() if form.is_multipart() else []:
            if part.get_param("name", header="content-disposition") != "pdf":
                continue
            data = part.get_payload(decode=True) or b""
            name = part.get_filename() or "ticket.pdf"
            messages.append(self.server.api.import_pdf(name, base64.b64encode(data).decode())["message"])
        if not messages:
            messages = ["Keine PDF erhalten: Das Formularfeld muss „pdf“ heißen."]
        text = "\n".join(messages)
        if "text/html" in self.headers.get("Accept", ""):
            return self._send(303, b"", "text/plain", {"Location": f"/?geteilt={quote(text)}"})
        self._send(200, text.encode(), "text/plain; charset=utf-8")

    def _own_origins(self) -> tuple[str, ...]:
        port = self.server.port
        public = tuple(f"https://{h}" for h in self.server.extra_hosts if ":" not in h)
        return (f"http://127.0.0.1:{port}", f"http://localhost:{port}", *public)

    def _host_ok(self) -> bool:
        port = self.server.port
        host = (self.headers.get("Host") or "").lower()
        return host in (f"127.0.0.1:{port}", f"localhost:{port}", *self.server.extra_hosts)

    def _download(self, result: tuple[str, bytes] | None, content_type: str):
        if not result:
            return self.send_error(404)
        name, body = result
        ascii_name = name.encode("ascii", "replace").decode()
        disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
        self._send(200, body, content_type, {"Content-Disposition": disposition})

    def _send(self, status: int, body: bytes, content_type: str, headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, val in (headers or {}).items():
            self.send_header(k, val)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _safe(fn, *args):
    try:
        return fn(*args)
    except KeyError:
        return None
