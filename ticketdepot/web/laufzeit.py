"""Running the web app: uvicorn on a socket bound right away, behind the interface the
launcher, the tray icon and the macOS menu bar (menubar.py) already use.

- The socket is bound in __init__, so a taken port raises OSError there (the launcher
  then falls back to a free one) and `port`/`url` are known before serving starts.
- `serve_forever()` blocks until `shutdown()`; `shutdown()` may come from any other
  thread and returns once the server has stopped.
- It starts fetching delays in the background (arbeiter.py), first for the journeys
  that ended since the last start.
"""

from __future__ import annotations

import os
import secrets
import socket
import threading

import uvicorn

from ..api import Api
from ..store import data_dir
from . import anmeldung, create_app
from .sicherheit import StartRefused, check_listen, extra_hosts


class Laufzeit:
    def __init__(self, api: Api, port: int):
        self.api = api
        self.token = secrets.token_urlsafe(24)
        self.on_quit = self.shutdown  # the launcher replaces this to also stop the tray icon
        # In a container the server must listen on 0.0.0.0 (TICKETDEPOT_HOST); Docker
        # then publishes the port on 127.0.0.1 only. The Host check is unchanged.
        host = os.environ.get("TICKETDEPOT_HOST", "127.0.0.1")
        self.zugang = _zugang(host) if anmeldung.hosted() else None
        if self.zugang is None:
            check_listen(host)
        self.extra_hosts = extra_hosts()
        self._socket = _bind(host, port)
        self.port = self._socket.getsockname()[1]
        app = create_app(api, token=self.token, port=self.port, hosts=self.extra_hosts,
                         quit_soon=self.quit_soon, zugang=self.zugang, verspaetungen=True)
        self.arbeiter = app.state.arbeiter
        # Fixed loop and protocol: no optional speed-ups picked at runtime, which keeps the
        # packaged app predictable. No log config: the packaged Windows app has no console.
        config = uvicorn.Config(app, loop="asyncio", http="h11", ws="none", lifespan="off",
                                log_config=None, access_log=False, proxy_headers=False,
                                server_header=False, timeout_graceful_shutdown=3)
        self._server = uvicorn.Server(config)
        self._started = threading.Event()
        self._stopped = threading.Event()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def serve_forever(self) -> None:
        self._started.set()
        self.arbeiter.anstossen(self.api.due_checks())  # delays of journeys over since the last start
        try:
            self._server.run(sockets=[self._socket])
        finally:
            self._stopped.set()

    def shutdown(self) -> None:
        self._server.should_exit = True
        if self._started.is_set():
            self._stopped.wait()

    def quit_soon(self) -> None:
        """Quit after the current response is out (shutdown() waits for it to finish)."""
        threading.Timer(0.3, self.on_quit).start()

    def server_close(self) -> None:
        self._socket.close()


def _zugang(host: str):
    """Home server: the login. A missing setting stops the start with zugang's own text."""
    from zugang import StartupError

    try:
        z = anmeldung.zugang(data_dir())
        z.check_startup(host)
    except StartupError as e:
        raise StartRefused(str(e)) from e
    return z


def _bind(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    if os.name != "nt":  # on Windows SO_REUSEADDR would let a second app take a busy port
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
        sock.listen(128)
    except OSError:
        sock.close()
        raise
    return sock
