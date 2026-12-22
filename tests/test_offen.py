"""Offen, Tickets hinzufügen, Info, and the delay checks on the server (docs/neubau-plan.md,
step 7). Example data: tests/beispiel.py. Delays are never fetched from the network here:
the worker either is off or calls a fake."""

import re
import threading
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ticketdepot import api as api_module
from ticketdepot import rules
from ticketdepot.web import create_app
from ticketdepot.web import arbeiter
from ticketdepot.web.arbeiter import Arbeiter
from tests.beispiel import fuellen

TOKEN = "test-token"
ORIGIN = "http://127.0.0.1:8775"
NOW = datetime(2026, 9, 30, 12, 0)
TESTDATEN = Path(__file__).parent.parent / "testdaten"
TICKET = TESTDATEN / "Ticket_900000000808_14.08.2026__TEST_08_hin_und_rueck.pdf"


def _app(tmp_path, monkeypatch, beispiel=True, verspaetungen=False):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(api_module, "_now", lambda: NOW)
    api = api_module.Api()
    if beispiel:
        fuellen(api)
    geprueft = []
    api.check = lambda journey_id: geprueft.append(journey_id)  # no network
    app = create_app(api, token=TOKEN, port=8775, verspaetungen=verspaetungen)
    return TestClient(app, base_url=ORIGIN), api, app.state.arbeiter, geprueft


@pytest.fixture
def app(tmp_path, monkeypatch):
    client, api, _, _ = _app(tmp_path, monkeypatch)
    with client:
        yield client, api


def post(client, pfad, data=None, **kw):
    return client.post(pfad, data={"_token": TOKEN, **(data or {})}, follow_redirects=False, **kw)


# ---------------------------------------------------------------- Offen


def test_offen_shows_what_needs_doing_and_one_summary_line(app):
    client, api = app
    data = api.overview()
    html = client.get("/").text
    ids = [int(i) for i in re.findall(r'<article class="gf-karte td-karte" id="fahrt-(\d+)"', html)]
    erwartet = [j["id"] for j in data["journeys"]
                if j["verdict"]["state"] in ("ask", "needs_arrival", "choose", "claim", "waiting")
                or j["verdict"]["due_soon"]]
    assert ids == erwartet and ids
    assert html.count("gf-knopf--haupt") == 1
    s = data["summary"]
    zeile = re.search(r'<p class="td-zahlen" id="zahlen">(.*?)</p>', html)[1]
    assert zeile.startswith(f"{s['open_count']} Ant") and f"{s['needs_input']} Frage" in zeile
    assert ("bald fällig" in zeile) == bool(s["due_soon"])  # only what is there
    assert 'href="/import"' in html and 'href="/ics/alle.ics"' in html


def test_offen_puts_the_journeys_of_today_on_top(app):
    client, api = app
    heute = next(j for j in api.overview()["journeys"] if j["verdict"]["state"] == "no_action")
    api_module._now = lambda: datetime.fromisoformat(heute["departure"]).replace(hour=6)
    try:
        html = client.get("/").text
    finally:
        api_module._now = lambda: NOW
    assert re.findall(r'<article class="gf-karte td-karte" id="fahrt-(\d+)"', html)[0] == str(heute["id"])


def test_an_action_on_offen_updates_the_summary_line(app):
    client, api = app
    j = next(j for j in api.overview()["journeys"] if j["verdict"]["state"] == "ask")
    card = client.post(f"/fahrt/{j['id']}/antwort", data={"_token": TOKEN, "ridden": "nein"},
                       headers={"HX-Request": "true", "HX-Current-URL": f"{ORIGIN}/"}).text
    zeile = re.search(r'<p class="td-zahlen" id="zahlen" hx-swap-oob="true">(.*?)</p>', card)[1]
    assert f"{api.overview()['summary']['needs_input']} Frage" in zeile
    assert f'<a href="/fahrt/{j["id"]}">' in card


def test_an_action_on_beantragt_updates_its_line(app):
    client, api = app
    j = next(j for j in api.overview()["journeys"] if j["verdict"]["state"] == "claimed")
    card = client.post(f"/fahrt/{j['id']}/angaben", data={"_token": TOKEN, "claim_status": "abgelehnt"},
                       headers={"HX-Request": "true", "HX-Current-URL": f"{ORIGIN}/beantragt"}).text
    assert re.search(r'id="zahlen" hx-swap-oob="true">Keine Anträge mehr offen\.</p>', card)


def test_offen_without_tickets_leads_to_the_import(tmp_path, monkeypatch):
    client, _, _, _ = _app(tmp_path, monkeypatch, beispiel=False)
    with client:
        html = client.get("/").text
    assert "Noch keine Tickets" in html and 'class="gf-knopf gf-knopf--haupt" href="/import"' in html


def test_offen_shows_what_was_shared_as_text(app):
    client, _ = app
    html = client.get("/?geteilt=Auftrag%201%20importiert.%0A%3Cb%3Ekaputt%3C%2Fb%3E").text
    assert '<p class="gf-hinweis">Auftrag 1 importiert.</p>' in html
    assert "&lt;b&gt;kaputt&lt;/b&gt;" in html and "<b>kaputt" not in html


# ---------------------------------------------------------------- Tickets hinzufügen


def test_import_several_pdfs_at_once_and_say_what_failed(tmp_path, monkeypatch):
    client, api, _, _ = _app(tmp_path, monkeypatch, beispiel=False)
    with client:
        files = [("pdf", (p.name, p.read_bytes(), "application/pdf")) for p in sorted(TESTDATEN.glob("Ticket_*.pdf"))[:2]]
        files.append(("pdf", ("rechnung.pdf", b"kein Ticket", "application/pdf")))
        answer = post(client, "/import", files=files)
    assert answer.status_code == 422  # one of them failed
    assert answer.text.count("importiert.</div>") == 2 and "rechnung.pdf" in answer.text
    assert 'gf-meldung--fehler' in answer.text and 'href="/"' in answer.text
    assert len({j["order_number"] for j in api.overview()["journeys"]}) == 2


def test_import_without_a_file(app):
    client, _ = app
    answer = post(client, "/import", files=[("pdf", ("", b"", "application/octet-stream"))])
    assert answer.status_code == 422 and "Keine Datei gewählt." in answer.text


def test_import_from_downloads_on_the_desktop(tmp_path, monkeypatch):
    client, api, _, _ = _app(tmp_path, monkeypatch, beispiel=False)
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    (home / "Downloads" / TICKET.name).write_bytes(TICKET.read_bytes())
    monkeypatch.setattr(Path, "home", lambda: home)
    with client:
        answer = post(client, "/import/downloads")
    assert answer.status_code == 200 and "1 neu importiert" in answer.text
    assert api.overview()["journeys"]


def test_the_import_page_takes_dropped_pdfs(app):
    client, _ = app
    html = client.get("/import").text
    assert re.search(r'<form class="td-ablage" method="post" action="/import" enctype="multipart/form-data" data-ablage>', html)
    assert 'type="file" accept="application/pdf,.pdf" multiple required' in html
    assert re.search(r'<script src="/statisch/ticketdepot\.js\?v=\w{8}" defer>', html)
    js = client.get("/statisch/ticketdepot.js").text
    assert "[data-ablage]" in js and "requestSubmit" in js


# ---------------------------------------------------------------- Info


def test_info_names_the_version_and_every_rule(app):
    client, _ = app
    from ticketdepot import __version__

    html = client.get("/info").text
    assert f"Ticketdepot {__version__}." in html
    for r in rules.RULES.values():
        assert r.title in html
    assert 'href="/info"' in client.get("/").text  # in the account menu


# ---------------------------------------------------------------- delays on the server


def test_the_worker_checks_one_after_another_and_counts():
    erledigt = []
    gate = threading.Event()

    def pruefe(i):
        gate.wait(2)
        if i == 2:
            raise ConnectionError("kein Netz")
        erledigt.append(i)

    a = Arbeiter(pruefe, an=True)
    a.anstossen([1, 2, 3])
    a.anstossen([3, 1])  # already waiting: not twice
    status = a.status()
    assert status["laeuft"] and status["gesamt"] == 3 and status["runde"] == 0
    gate.set()
    assert a.warten()
    assert erledigt == [1, 3]  # an error does not stop the next one
    assert a.status() == {"laeuft": False, "fertig": 3, "gesamt": 3, "fehler": 1, "runde": 1}


def test_a_worker_that_is_off_does_nothing():
    a = Arbeiter(lambda i: pytest.fail("no checks when off"), an=False)
    a.anstossen([1])
    a.nachsehen(lambda: [1])
    assert a.status()["gesamt"] == 0


def test_offen_starts_a_round_at_most_every_15_minutes(monkeypatch):
    monkeypatch.setattr(arbeiter.time, "monotonic", lambda: 60.0)  # 1 min after boot: Windows CI
    geprueft = []
    a = Arbeiter(geprueft.append, an=True)
    a.nachsehen(lambda: [1])
    assert a.warten() and geprueft == [1]
    a.nachsehen(lambda: [2])  # just ran
    assert a.warten() and geprueft == [1]
    monkeypatch.setattr("ticketdepot.web.arbeiter.time.monotonic", lambda: 10**9)
    a.nachsehen(lambda: [2])
    assert a.warten() and geprueft == [1, 2]


def test_check_on_a_card_and_the_status_line(tmp_path, monkeypatch):
    client, api, arbeiter, geprueft = _app(tmp_path, monkeypatch, verspaetungen=True)
    gate = threading.Event()
    api.check = lambda i: (gate.wait(2), geprueft.append(i))
    arbeiter._pruefe = api.check
    j = next(j for j in api.overview()["journeys"] if j["verdict"]["state"] == "waiting")
    with client:
        html = client.get(f"/fahrt/{j['id']}").text
        assert f'action="/fahrt/{j["id"]}/pruefen"' in html
        card = client.post(f"/fahrt/{j['id']}/pruefen", data={"_token": TOKEN},
                           headers={"HX-Request": "true", "HX-Current-URL": f"{ORIGIN}/fahrt/{j['id']}"}).text
        assert 'id="pruefung"' in card and 'hx-trigger="every 3s"' in card
        assert "Verspätungen werden abgerufen … 0 von 1" in card
        assert 'hx-get="/pruefen/status?runde=0"' in card
        laufend = client.get("/pruefen/status?runde=0")
        assert 'hx-trigger="every 3s"' in laufend.text and "HX-Refresh" not in laufend.headers
        gate.set()
        assert arbeiter.warten()
        fertig = client.get("/pruefen/status?runde=0")
        assert fertig.headers["HX-Refresh"] == "true"  # the page reloads with the new delays
        ruhig = client.get("/pruefen/status?runde=1")
        assert "HX-Refresh" not in ruhig.headers and "hx-trigger" not in ruhig.text
    assert geprueft == [j["id"]]


def test_check_all_and_import_start_the_worker(tmp_path, monkeypatch):
    client, api, arbeiter, geprueft = _app(tmp_path, monkeypatch, verspaetungen=True)
    faellig = api.due_checks()
    assert faellig
    with client:
        answer = post(client, "/pruefen", headers={"Referer": f"{ORIGIN}/alle?frist=1"})
        assert answer.status_code == 303 and answer.headers["location"] == "/alle"
        assert arbeiter.warten() and sorted(geprueft) == sorted(faellig)
        assert 'action="/pruefen"' in client.get("/alle").text
        geprueft.clear()
        post(client, "/fahrt/1/antwort-zuruecksetzen")  # nothing to fetch for that
        assert arbeiter.warten() and geprueft == []
