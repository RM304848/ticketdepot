"""The web server (ticketdepot/web/): only our own page may call the API; downloads come as attachments.

Each test talks to a real server on a free port, through the same Laufzeit the launcher uses."""

import http.client
import json
import re
import threading
from pathlib import Path

import pytest

from ticketdepot.api import Api
from ticketdepot.web.laufzeit import Laufzeit


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    srv = Laufzeit(Api(), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def request(srv, method, path, body=None, headers=None, host=None):
    con = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    con.putrequest(method, path, skip_host=True)
    con.putheader("Host", host or f"127.0.0.1:{srv.port}")
    data = json.dumps(body).encode() if body is not None else b""
    for k, v in {"Content-Length": str(len(data)), **(headers or {})}.items():
        con.putheader(k, v)
    con.endheaders(data)
    res = con.getresponse()
    return res.status, res.headers, res.read()  # header names are case-insensitive


def test_page_carries_token_and_version(server):
    status, _, body = request(server, "GET", "/")
    assert status == 200
    assert re.search(rb'name="csrf" content="([^"]+)"', body)[1].decode() == server.token
    assert b"{{VERSION}}" not in body


def test_api_needs_the_token(server):
    assert request(server, "POST", "/api/overview", [])[0] == 403
    status, _, body = request(server, "POST", "/api/overview", [], {"X-Ticketdepot-Token": server.token})
    assert status == 200 and json.loads(body)["journeys"] == []


def test_foreign_host_and_origin_are_rejected(server):
    assert request(server, "GET", "/", host="evil.example")[0] == 403
    headers = {"X-Ticketdepot-Token": server.token, "Origin": "https://evil.example"}
    assert request(server, "POST", "/api/overview", [], headers)[0] == 403


def test_internal_methods_are_not_callable(server):
    headers = {"X-Ticketdepot-Token": server.token}
    for method in ("_view", "proof", "calendar", "ticket_pdf"):
        assert request(server, "POST", f"/api/{method}", [1], headers)[0] == 404


def test_ping_and_bulk_calendar(server):
    assert json.loads(request(server, "GET", "/api/ping")[2])["app"] == "ticketdepot"
    status, headers, body = request(server, "GET", "/ics/alle.ics")
    assert status == 200 and headers["Content-Disposition"].startswith("attachment;")
    assert body.startswith(b"BEGIN:VCALENDAR\r\n")


def test_unknown_downloads_404(server):
    assert request(server, "GET", "/proof/999.pdf")[0] == 404
    assert request(server, "GET", "/ticket/1.pdf")[0] == 404
    assert request(server, "GET", "/../ticketdepot/api.py")[0] == 404


def test_quit_needs_the_token_and_stops_the_server(server):
    quit_called = threading.Event()
    server.on_quit = quit_called.set
    assert request(server, "POST", "/api/quit", [])[0] == 403
    assert not quit_called.wait(0.6)
    status, _, body = request(server, "POST", "/api/quit", [], {"X-Ticketdepot-Token": server.token})
    assert status == 200 and json.loads(body) is True
    assert quit_called.wait(2)


def test_quit_really_ends_serve_forever(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    srv = Laufzeit(Api(), 0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    assert request(srv, "POST", "/api/quit", [], {"X-Ticketdepot-Token": srv.token})[0] == 200
    t.join(3)
    assert not t.is_alive()
    srv.server_close()


def test_installable_app_files_are_served_with_their_types(server):
    for path, kind in (("/manifest.json", "application/json"), ("/sw.js", "text/javascript"),
                       ("/offline.html", "text/html"), ("/icons/icon-192.png", "image/png"),
                       ("/icons/apple-touch-icon.png", "image/png")):
        status, headers, _ = request(server, "GET", path)
        assert status == 200 and headers["Content-Type"].startswith(kind), path


TICKET = Path(__file__).parent.parent / "testdaten" / "Ticket_900000000808_14.08.2026__TEST_08_hin_und_rueck.pdf"


def _share(srv, files, headers=None, host=None):
    """POST /teilen as an iPhone Shortcut sends it: multipart, no Origin, no token."""
    grenze = "----teilen"
    body = b"".join(
        f'--{grenze}\r\nContent-Disposition: form-data; name="{feld}"; filename="{name}"\r\n'
        f"Content-Type: application/pdf\r\n\r\n".encode() + inhalt + b"\r\n"
        for feld, name, inhalt in files) + f"--{grenze}--\r\n".encode()
    con = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
    con.putrequest("POST", "/teilen", skip_host=True)
    con.putheader("Host", host or f"127.0.0.1:{srv.port}")
    for k, v in {"Content-Type": f"multipart/form-data; boundary={grenze}",
                 "Content-Length": str(len(body)), **(headers or {})}.items():
        con.putheader(k, v)
    con.endheaders(body)
    res = con.getresponse()
    return res.status, res.headers, res.read()  # header names are case-insensitive


def test_a_shortcut_shares_a_ticket_without_token(server):
    status, headers, body = _share(server, [("pdf", "geteilt.pdf", TICKET.read_bytes())])
    assert status == 200 and headers["Content-Type"].startswith("text/plain")
    assert body.decode().startswith("Auftrag 900000000808 (") and body.decode().endswith("importiert.")
    fahrten = len(server.api.overview()["journeys"])
    assert fahrten
    # Shared again: recognised, not doubled.
    _, _, again = _share(server, [("pdf", "geteilt.pdf", TICKET.read_bytes())])
    assert again.decode().endswith("aktualisiert.") and len(server.api.overview()["journeys"]) == fahrten


def test_sharing_refuses_other_sites_and_hosts(server):
    pdf = [("pdf", "x.pdf", TICKET.read_bytes())]
    assert _share(server, pdf, headers={"Origin": "https://example.org"})[0] == 403
    assert _share(server, pdf, headers={"Origin": "null"})[0] == 403
    assert _share(server, pdf, host="example.org")[0] == 403
    assert not server.api.overview()["journeys"]


def test_sharing_says_what_went_wrong(server):
    status, _, body = _share(server, [("datei", "x.pdf", TICKET.read_bytes())])
    assert status == 200 and "„pdf“" in body.decode()
    status, _, body = _share(server, [("pdf", "rechnung.pdf", b"not a ticket")])
    assert status == 200 and "rechnung.pdf" in body.decode()
    assert not server.api.overview()["journeys"]


def test_a_browser_share_returns_to_the_list(server):
    status, headers, _ = _share(server, [("pdf", "x.pdf", TICKET.read_bytes())],
                                headers={"Accept": "text/html", "Origin": f"http://127.0.0.1:{server.port}"})
    assert status == 303 and headers["Location"].startswith("/?geteilt=")


def test_without_login_only_this_computer(tmp_path, monkeypatch):
    from ticketdepot.web.sicherheit import StartRefused, check_listen

    monkeypatch.delenv("TICKETDEPOT_ONLY_THIS_COMPUTER", raising=False)
    check_listen("127.0.0.1")
    with pytest.raises(StartRefused, match="TICKETDEPOT_ONLY_THIS_COMPUTER"):
        check_listen("0.0.0.0")
    monkeypatch.setenv("TICKETDEPOT_ONLY_THIS_COMPUTER", "1")
    check_listen("0.0.0.0")


def test_home_server_names_are_accepted(tmp_path, monkeypatch):
    """Behind Caddy and the Pocket ID gate: the HTTPS address and the service name."""
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("TICKETDEPOT_HOSTS", "tickets.example.test, ticketdepot:8790")
    srv = Laufzeit(Api(), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert request(srv, "GET", "/", host="tickets.example.test")[0] == 200
        assert request(srv, "GET", "/manifest.json", host="ticketdepot:8790")[0] == 200
        assert request(srv, "GET", "/", host="evil.example")[0] == 403
        token = {"X-Ticketdepot-Token": srv.token}
        own = {**token, "Origin": "https://tickets.example.test"}
        assert request(srv, "POST", "/api/overview", [], own, host="tickets.example.test")[0] == 200
        foreign = {**token, "Origin": "https://evil.example"}
        assert request(srv, "POST", "/api/overview", [], foreign, host="tickets.example.test")[0] == 403
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_taken_port_fails_right_away(tmp_path, monkeypatch):
    """The launcher falls back to a free port when the fixed one is taken: it needs the error
    when the server is created, not later when it starts serving."""
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    first = Laufzeit(Api(), 0)
    try:
        with pytest.raises(OSError):
            Laufzeit(Api(), first.port)
    finally:
        first.server_close()
