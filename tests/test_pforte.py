"""The Pocket ID gate (ticketdepot/pforte.py). Needs zugang (vendor/); skipped without it.

No test talks to a real Pocket ID: a test creates the session in zugang's store itself,
the way the return from Pocket ID would."""

import time

import pytest

pytest.importorskip("zugang")
from fastapi.testclient import TestClient  # noqa: E402
from zugang import StartupError  # noqa: E402

from ticketdepot.pforte import create_app  # noqa: E402

ENV = {
    "TICKETDEPOT_LOGIN": "pocket-id",
    "TICKETDEPOT_OIDC_ISSUER": "https://id.example.test",
    "TICKETDEPOT_OIDC_CLIENT_ID": "ticketdepot",
    "TICKETDEPOT_OIDC_CLIENT_SECRET": "secret",
    "TICKETDEPOT_PUBLIC_URL": "https://tickets.example.test",
}


@pytest.fixture
def gate(tmp_path):
    app, z = create_app(daten=tmp_path, env=ENV)
    with TestClient(app, base_url="https://tickets.example.test") as client:
        yield client, z


def session(z, groups):
    user = z.store.add_user("Invented", None, ("user",), external_id="sub-1")
    now = time.time()
    return z.store.create_session(user, groups, now + 3600, now)


def test_only_with_pocket_id(tmp_path):
    with pytest.raises(StartupError, match="TICKETDEPOT_LOGIN"):
        create_app(daten=tmp_path, env={})


def test_a_page_without_session_goes_to_pocket_id_and_back(gate):
    client, _ = gate
    answer = client.get("/_pruefen", follow_redirects=False,
                        headers={"X-Forwarded-Method": "GET", "X-Forwarded-Uri": "/?geteilt=a b"})
    assert answer.status_code == 303
    assert answer.headers["location"] == "/auth/login?next=/%3Fgeteilt%3Da%20b"


def test_api_calls_without_session_get_401(gate):
    client, _ = gate
    answer = client.get("/_pruefen", follow_redirects=False,
                        headers={"X-Forwarded-Method": "POST", "X-Forwarded-Uri": "/api/overview"})
    assert answer.status_code == 401


def test_no_foreign_redirect_target(gate):
    client, _ = gate
    answer = client.get("/_pruefen", follow_redirects=False,
                        headers={"X-Forwarded-Method": "GET", "X-Forwarded-Uri": "//evil.example"})
    assert answer.headers["location"] == "/auth/login?next=/"


def test_session_with_the_group_passes(gate):
    client, z = gate
    client.cookies.set("ticketdepot_zugang", session(z, ["app-ticketdepot-user"]))
    assert client.get("/_pruefen", headers={"X-Forwarded-Method": "POST"}).status_code == 200


def test_session_without_the_group_does_not(gate):
    client, z = gate
    client.cookies.set("ticketdepot_zugang", session(z, ["app-finos-user"]))
    answer = client.get("/_pruefen", follow_redirects=False, headers={"X-Forwarded-Method": "GET"})
    assert answer.status_code == 303


def test_health_check_needs_no_login(gate):
    client, _ = gate
    assert client.get("/healthz").status_code == 200
