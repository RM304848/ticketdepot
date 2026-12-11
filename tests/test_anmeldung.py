"""The login on the home server (web/anmeldung.py), and what the page leaves out there.

No test talks to a real Pocket ID: a test creates the session in zugang's store itself,
the way the return from Pocket ID would. Needs zugang (vendor/); skipped without it."""

import subprocess
import sys
import time

import pytest

pytest.importorskip("zugang")
from fastapi.testclient import TestClient  # noqa: E402

from ticketdepot.api import Api  # noqa: E402
from ticketdepot.web import create_app  # noqa: E402
from ticketdepot.web.nutzer import Nutzer  # noqa: E402
from ticketdepot.web.anmeldung import zugang  # noqa: E402
from ticketdepot.web.laufzeit import Laufzeit  # noqa: E402
from ticketdepot.web.sicherheit import StartRefused  # noqa: E402

HOST = "tickets.example.test"
ENV = {
    "TICKETDEPOT_LOGIN": "pocket-id",
    "TICKETDEPOT_OIDC_ISSUER": "https://id.example.test",
    "TICKETDEPOT_OIDC_CLIENT_ID": "ticketdepot",
    "TICKETDEPOT_OIDC_CLIENT_SECRET": "secret",
    "TICKETDEPOT_PUBLIC_URL": f"https://{HOST}",
}
TOKEN = "test-token"


@pytest.fixture
def hosted(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    z = zugang(tmp_path, ENV)
    quits = []
    app = create_app(None, token=TOKEN, port=8790, hosts=(HOST,), quit_soon=lambda: quits.append(1), zugang=z,
                     nutzer=Nutzer(tmp_path / "basis"))
    with TestClient(app, base_url=f"https://{HOST}") as client:
        yield client, z, quits


def login(client, z, groups=("app-ticketdepot-user",)):
    user = z.store.add_user("Invented", None, ("user",), external_id="sub-1")
    now = time.time()
    client.cookies.set("ticketdepot_zugang", z.store.create_session(user, list(groups), now + 3600, now))


def post(client, path, body=b"[]", **headers):
    return client.post(path, content=body, follow_redirects=False,
                       headers={"X-Ticketdepot-Token": TOKEN, "Origin": f"https://{HOST}", **headers})


def test_a_page_without_session_goes_to_pocket_id_and_back(hosted):
    client, _, _ = hosted
    answer = client.get("/?geteilt=a b", follow_redirects=False)
    assert answer.status_code == 303
    # `next` carries the address as it was sent (a%20b), quoted once more for the query
    assert answer.headers["location"] == "/auth/login?next=/%3Fgeteilt%3Da%2520b"
    assert client.get("/ics/alle.ics", follow_redirects=False).status_code == 303


def test_forms_and_shares_without_session_get_401(hosted):
    client, _, _ = hosted
    assert post(client, "/pruefen").status_code == 401
    share = client.post("/teilen", files={"pdf": ("x.pdf", b"%PDF", "application/pdf")})
    assert share.status_code == 401


def test_htmx_without_session_goes_to_the_login_and_back_to_its_page(hosted):
    """A form or filter on a page whose session ran out: the whole page goes to the login."""
    client, _, _ = hosted
    htmx = {"HX-Request": "true", "HX-Current-URL": f"https://{HOST}/fahrt/3?x=1"}
    for answer in (post(client, "/fahrt/3/antwort", **htmx),
                   client.get("/alle?frist=1", headers={**htmx, "HX-Target": "liste"})):
        assert answer.status_code == 401
        assert answer.headers["HX-Redirect"] == "/auth/login?next=/fahrt/3%3Fx%3D1"


def test_session_with_the_group_passes(hosted):
    client, z, _ = hosted
    login(client, z)
    assert client.get("/").status_code == 200
    assert post(client, "/pruefen").status_code == 303


def test_session_without_the_group_does_not(hosted):
    client, z, _ = hosted
    login(client, z, groups=("app-finos-user",))
    assert client.get("/", follow_redirects=False).status_code == 303
    assert post(client, "/pruefen").status_code == 401


def test_only_the_listed_paths_need_no_login(hosted):
    client, _, _ = hosted
    for path in ("/healthz", "/api/ping", "/manifest.json", "/manifest.webmanifest", "/sw.js",
                 "/gefuehl/offline", "/icons/icon-192.png", "/statisch/ticketdepot.css"):
        assert client.get(path, follow_redirects=False).status_code == 200, path
    for path in ("/", "/alle", "/vorrat", "/beantragt", "/import", "/info", "/fahrt/1", "/fahrt/1/antrag",
                 "/ticket/1/loeschen", "/pruefen/status", "/ticket/1.pdf", "/proof/1.pdf", "/evidence/1.jpg",
                 "/ics/1.ics"):
        assert client.get(path, follow_redirects=False).status_code == 303, path


def test_the_host_check_still_comes_first(hosted):
    client, z, _ = hosted
    login(client, z)
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 403
    assert post(client, "/pruefen", Origin="https://evil.example").status_code == 403
    assert post(client, "/pruefen", **{"X-Ticketdepot-Token": "wrong"}).status_code == 403


def test_no_quit_and_no_downloads_folder_on_the_home_server(hosted):
    client, z, quits = hosted
    login(client, z)
    page, imports = client.get("/").text, client.get("/import").text
    assert 'href="/beenden"' not in page and "Aus Downloads" not in imports
    assert 'action="/abmelden"' in page and "Vom Telefon teilen" in imports
    assert "Auf deinem Heimserver" in client.get("/info").text
    assert client.get("/beenden").status_code == 404
    assert post(client, "/beenden").status_code in (404, 405)
    assert post(client, "/import/downloads").status_code in (404, 405)
    assert not quits


def test_the_desktop_app_keeps_both(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    app = create_app(Api(), token=TOKEN, port=8775)
    with TestClient(app, base_url="http://127.0.0.1:8775") as client:
        page, imports = client.get("/").text, client.get("/import").text
        assert 'href="/beenden"' in page and 'action="/abmelden"' not in page
        assert 'action="/import/downloads"' in imports and "Vom Telefon teilen" not in imports
        assert "Lokale App" in client.get("/info").text


def test_the_desktop_app_never_loads_zugang(tmp_path):
    """The packaged app excludes zugang; the standalone path must not need it."""
    code = ("import os, sys; os.environ.pop('TICKETDEPOT_LOGIN', None);"
            f"os.environ['TICKETDEPOT_DATA'] = {str(tmp_path)!r};"
            "from ticketdepot.api import Api; from ticketdepot.web.laufzeit import Laufzeit;"
            "s = Laufzeit(Api(), 0); s.server_close();"
            "assert s.zugang is None; assert 'zugang' not in sys.modules, 'zugang loaded'")
    subprocess.run([sys.executable, "-c", code], check=True)


def test_missing_login_settings_stop_the_start(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("TICKETDEPOT_LOGIN", "pocket-id")
    for key in ("ISSUER", "CLIENT_ID", "CLIENT_SECRET"):
        monkeypatch.delenv(f"TICKETDEPOT_OIDC_{key}", raising=False)
    with pytest.raises(StartRefused, match="TICKETDEPOT_OIDC_"):
        Laufzeit(None, 0)


def test_with_the_settings_the_server_has_a_login(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    srv = Laufzeit(None, 0)
    try:
        assert srv.zugang is not None and srv.zugang.mode == "pocket-id"
        assert (tmp_path / "data" / "zugang.sqlite").exists()
    finally:
        srv.server_close()
