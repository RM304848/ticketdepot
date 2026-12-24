"""Die Zeile unter der Kachel auf dem Launchpad (GET /launchpad/zeile, zugang 0.4.0): dieselbe
wie oben auf „Offen“. Nur auf dem Heimserver und nur mit LAUNCHPAD_KEY."""

import time
from datetime import datetime
from pathlib import Path

import pytest

pytest.importorskip("zugang")
from fastapi.testclient import TestClient  # noqa: E402

from ticketdepot import api as api_module  # noqa: E402
from ticketdepot.web import create_app  # noqa: E402
from ticketdepot.web.anmeldung import zugang  # noqa: E402
from ticketdepot.web.nutzer import Nutzer  # noqa: E402

from .beispiel import fuellen  # noqa: E402

TESTDATEN = Path(__file__).parent.parent / "testdaten"
OFFEN_NICHTS = TESTDATEN / "Ticket_900000000101_14.08.2026__TEST_01_puenktlich.pdf"
HOST = "tickets.example.test"
INTERN = "ticketdepot:8790"  # how the Launchpad reaches the app inside the Docker network
SCHLUESSEL = "k" * 40
ENV = {
    "TICKETDEPOT_LOGIN": "pocket-id",
    "TICKETDEPOT_OIDC_ISSUER": "https://id.example.test",
    "TICKETDEPOT_OIDC_CLIENT_ID": "ticketdepot",
    "TICKETDEPOT_OIDC_CLIENT_SECRET": "secret",
    "TICKETDEPOT_PUBLIC_URL": f"https://{HOST}",
}


@pytest.fixture(autouse=True)
def festes_heute(monkeypatch):
    monkeypatch.setattr(api_module, "_now", lambda: datetime(2026, 9, 2, 12, 0))


def server(tmp_path, monkeypatch, env):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    z = zugang(tmp_path, env)
    nutzer = Nutzer(tmp_path / "basis")
    app = create_app(None, token="t", port=8790, hosts=(HOST, INTERN), zugang=z, nutzer=nutzer)
    return z, nutzer, TestClient(app, base_url=f"http://{INTERN}")


def person(z, sub):
    return z.store.add_user(sub, None, ("user",), external_id=sub)


def zeile(client, sub, schluessel=SCHLUESSEL):
    return client.get("/launchpad/zeile", follow_redirects=False,
                      headers={"Authorization": f"Bearer {schluessel}", "X-Person": sub})


@pytest.fixture
def welt(tmp_path, monkeypatch):
    z, nutzer, client = server(tmp_path, monkeypatch, ENV | {"LAUNCHPAD_KEY": SCHLUESSEL})
    with client:
        yield z, nutzer, client


def test_the_line_of_offen_and_two_people_stay_apart(welt):
    z, nutzer, client = welt
    anna, ben = person(z, "anna"), person(z, "ben")
    fuellen(nutzer.fuer(anna).api)
    nutzer.fuer(ben).api.import_bytes("t.pdf", OFFEN_NICHTS.read_bytes())
    antwort = zeile(client, "anna")
    assert antwort.status_code == 200
    text = antwort.json()["zeile"]
    assert text == "1 Antrag bereit, 17,50 € · 2 Fragen"
    session = z.store.create_session(anna, ["app-ticketdepot-user"], time.time() + 3600, time.time())
    seite = client.get("/", headers={"Host": HOST, "Cookie": f"ticketdepot_zugang={session}"}).text
    assert text in seite
    assert zeile(client, "ben").json() == {"zeile": None}  # ein pünktlicher Zug: nichts offen
    assert "set-cookie" not in antwort.headers


def test_unknown_person_gets_nothing_and_no_folder(welt, tmp_path):
    z, _, client = welt
    carl = person(z, "carl")  # signed in once, never a ticket
    assert zeile(client, "carl").json() == {"zeile": None}
    assert zeile(client, "niemand").json() == {"zeile": None}
    assert not (tmp_path / "basis" / "nutzer" / carl).exists()


def test_wrong_key_and_other_methods_and_paths(welt):
    _, _, client = welt
    assert zeile(client, "anna", "falsch").status_code == 401
    assert client.get("/launchpad/zeile", follow_redirects=False).status_code == 401
    assert client.post("/launchpad/zeile").status_code in (401, 403)
    for pfad in ("/launchpad", "/launchpad/zeile/x", "/launchpad/andere"):
        assert client.get(pfad, follow_redirects=False).status_code == 303, pfad
    assert zeile(client, "anna").status_code == 200
    antwort = client.get("/launchpad/zeile", headers={"Host": "evil.example"})
    assert antwort.status_code == 403


def test_without_the_key_there_is_no_route(tmp_path, monkeypatch):
    _, _, client = server(tmp_path, monkeypatch, ENV)
    with client:
        assert zeile(client, "anna").status_code == 404
