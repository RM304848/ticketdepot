"""The home server with one Api per signed-in person (web/nutzer.py, web/__init__.py).

Smoke tests only: two people, one ticket. The full separation tests come with a later
change. Like test_anmeldung.py, no test talks to Pocket ID; sessions are created in
zugang's store directly. Needs zugang (vendor/); skipped without it."""

import time
from pathlib import Path

import pytest

pytest.importorskip("zugang")
from fastapi.testclient import TestClient  # noqa: E402

from ticketdepot.web import create_app  # noqa: E402
from ticketdepot.web.anmeldung import zugang  # noqa: E402
from ticketdepot.web.nutzer import Nutzer  # noqa: E402

TESTDATEN = Path(__file__).parent.parent / "testdaten"
TICKET = TESTDATEN / "Ticket_900000000808_14.08.2026__TEST_08_hin_und_rueck.pdf"
BESTELLUNG = "900000000808"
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
def zwei(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    z = zugang(tmp_path, ENV)
    nutzer = Nutzer(tmp_path / "basis")
    app = create_app(None, token=TOKEN, port=8790, hosts=(HOST,), zugang=z, nutzer=nutzer)
    with TestClient(app, base_url=f"https://{HOST}") as client:
        yield client, z, nutzer, tmp_path


def anmelden(z, sub: str) -> tuple[str, str]:
    """(user_id, session cookie) of a person in the app group."""
    user = z.store.add_user(sub, None, ("user",), external_id=sub)
    now = time.time()
    return user, z.store.create_session(user, ["app-ticketdepot-user"], now + 3600, now)


def get(client, cookie, path):
    return client.get(path, headers={"Cookie": f"ticketdepot_zugang={cookie}"}, follow_redirects=False)


def post(client, cookie, path, **kwargs):
    return client.post(path, headers={"Cookie": f"ticketdepot_zugang={cookie}", "X-Ticketdepot-Token": TOKEN,
                                      "Origin": f"https://{HOST}"}, follow_redirects=False, **kwargs)


def test_a_ticket_of_one_person_is_not_shown_to_the_other(zwei):
    client, z, nutzer, tmp = zwei
    anna, anna_cookie = anmelden(z, "anna")
    _, ben_cookie = anmelden(z, "ben")

    answer = post(client, anna_cookie, "/import", files={"pdf": (TICKET.name, TICKET.read_bytes(), "application/pdf")})
    assert answer.status_code == 200, answer.text
    journey_id = nutzer.fuer(anna).api.overview()["journeys"][0]["id"]
    assert f'href="/fahrt/{journey_id}"' in get(client, anna_cookie, "/alle").text

    assert "/fahrt/" not in get(client, ben_cookie, "/").text
    assert "/fahrt/" not in get(client, ben_cookie, "/alle").text
    assert get(client, anna_cookie, f"/fahrt/{journey_id}").status_code == 200
    assert get(client, ben_cookie, f"/fahrt/{journey_id}").status_code == 404
    assert get(client, ben_cookie, f"/ticket/{BESTELLUNG}.pdf").status_code == 404
    assert get(client, ben_cookie, f"/ics/{journey_id}.ics").status_code == 404
    assert get(client, ben_cookie, "/pruefen/status").status_code == 200

    # each person has a folder of their own; no shared Api folder was created
    assert nutzer.fuer(anna).api.daten == tmp / "basis" / "nutzer" / anna
    assert not (tmp / "data" / "ticketdepot.sqlite").exists()


def test_public_paths_touch_no_person_data(zwei):
    client, z, _, tmp = zwei
    for path in ("/healthz", "/api/ping", "/manifest.json", "/sw.js"):
        assert client.get(path, follow_redirects=False).status_code == 200, path
    assert not (tmp / "basis").exists()  # no folder was opened for anyone
    assert get(client, "", "/").status_code == 303  # the data pages still need a login
