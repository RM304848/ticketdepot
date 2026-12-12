"""Das Kalenderabo auf dem Heimserver (ticketdepot/web/kalenderabo.py): eine Adresse je Person,
ohne Anmeldung abrufbar, mit dem Geheimnis im Pfad.

Zwei Personen wie in test_nutzer_trennung.py: A (Anna, Ticket 900000000808, Fahrten 1 und 2) und
B (Ben, Ticket 900000000101, Fahrt 1). Die Regeln sind nicht Gegenstand dieser Datei: jede Fahrt
bekommt eine feste Vorrat-Frist mit Nachweis (rules.evaluate ist gestubbt), damit die Datei
echte Termine mit allen Feldern hat. Der Kalendereintrag selbst (calendar_ics.event) läuft echt.
Kein Netz: Verspätungen werden nicht geholt.
"""

import os
import re
import stat
import time
import types
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest

pytest.importorskip("zugang")
from fastapi.testclient import TestClient  # noqa: E402

from ticketdepot import api as api_module  # noqa: E402
from ticketdepot import calendar_ics, rules  # noqa: E402
from ticketdepot.api import Api  # noqa: E402
from ticketdepot.web import create_app  # noqa: E402
from ticketdepot.web.anmeldung import zugang  # noqa: E402
from ticketdepot.web.nutzer import Nutzer  # noqa: E402

TESTDATEN = Path(__file__).parent.parent / "testdaten"
TICKET_A = TESTDATEN / "Ticket_900000000808_14.08.2026__TEST_08_hin_und_rueck.pdf"
TICKET_B = TESTDATEN / "Ticket_900000000101_14.08.2026__TEST_01_puenktlich.pdf"
BESTELLUNG_A = "900000000808"
ZUEGE_A = ("ICE 726", "ICE 619")
ZUG_B = "ICE 525"
HOST = "tickets.example.test"
ENV = {
    "TICKETDEPOT_LOGIN": "pocket-id",
    "TICKETDEPOT_OIDC_ISSUER": "https://id.example.test",
    "TICKETDEPOT_OIDC_CLIENT_ID": "ticketdepot",
    "TICKETDEPOT_OIDC_CLIENT_SECRET": "secret",
    "TICKETDEPOT_PUBLIC_URL": f"https://{HOST}",
}
TOKEN = "test-token"
NICHT_GEFUNDEN = (404, "Not Found")


@pytest.fixture(autouse=True)
def festes_heute(monkeypatch):
    monkeypatch.setattr(api_module, "_now", lambda: datetime(2026, 8, 16, 12, 0))


@pytest.fixture(autouse=True)
def feste_frist(monkeypatch):
    """Jede Fahrt: Vorrat-Frist bis 14.08.2027 mit Nachweis, Termin am 15.07.2027."""
    echt = rules.evaluate

    def mit_frist(*args, **kwargs):
        return replace(echt(*args, **kwargs), state="reuse", due="2027-08-14", due_kind="vorrat",
                       action_date="2027-07-15", reuse_until="2027-08-14", claim_kind=None,
                       claim_limit="2027-08-14")

    monkeypatch.setattr(api_module.rules, "evaluate", mit_frist)


@pytest.fixture
def welt(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    z = zugang(tmp_path, ENV)
    nutzer = Nutzer(tmp_path / "basis")
    app = create_app(None, token=TOKEN, port=8790, hosts=(HOST,), zugang=z, nutzer=nutzer)
    with TestClient(app, base_url=f"https://{HOST}") as client:
        anna, anna_cookie = anmelden(z, "anna")
        ben, ben_cookie = anmelden(z, "ben")
        for cookie, ticket in ((anna_cookie, TICKET_A), (ben_cookie, TICKET_B)):
            antwort = post(client, cookie, "/import", files={"pdf": (ticket.name, ticket.read_bytes(), "application/pdf")})
            assert antwort.status_code == 200, antwort.text
        yield types.SimpleNamespace(
            app=app, client=client, z=z, nutzer=nutzer, basis=tmp_path / "basis",
            a=types.SimpleNamespace(id=anna, cookie=anna_cookie),
            b=types.SimpleNamespace(id=ben, cookie=ben_cookie),
        )


# ----------------------------------------------------------------- Helfer


def anmelden(z, sub: str) -> tuple[str, str]:
    user = z.store.add_user(sub, None, ("user",), external_id=sub)
    now = time.time()
    return user, z.store.create_session(user, ["app-ticketdepot-user"], now + 3600, now)


def get(client, cookie, path):
    return client.get(path, headers={"Cookie": f"ticketdepot_zugang={cookie}"}, follow_redirects=False)


def post(client, cookie, path, **kwargs):
    return client.post(path, headers={"Cookie": f"ticketdepot_zugang={cookie}", "X-Ticketdepot-Token": TOKEN,
                                      "Origin": f"https://{HOST}"}, follow_redirects=False, **kwargs)


def einschalten(welt, person) -> str:
    """Schaltet das Abo der Person über die Verwaltung ein und gibt das Geheimnis zurück."""
    antwort = post(welt.client, person.cookie, "/kalenderabo/erneuern")
    assert antwort.status_code == 303, antwort.text
    return geheimnis(welt, person)


def geheimnis(welt, person) -> str:
    return (welt.basis / "nutzer" / person.id / "kalender.token").read_text(encoding="utf-8")


def abo(welt, person_id: str, wert: str, methode: str = "GET"):
    return welt.client.request(methode, f"/kalender/{person_id}/{wert}.ics", follow_redirects=False)


def entfaltet(text: str) -> str:
    return text.replace("\r\n ", "")


def ordner_liste(welt) -> list[str]:
    wurzel = welt.basis / "nutzer"
    return sorted(p.name for p in wurzel.iterdir()) if wurzel.exists() else []


# ----------------------------------------------------------------- Abruf


def test_abo_ohne_sitzung_liefert_nur_as_termine(welt):
    geheim = einschalten(welt, welt.a)
    antwort = abo(welt, welt.a.id, geheim)
    assert antwort.status_code == 200
    assert antwort.headers["content-type"].startswith("text/calendar")
    assert antwort.headers["cache-control"] == "private, no-store"
    text = entfaltet(antwort.text)
    assert text.count("BEGIN:VEVENT") == 2  # A hat zwei Fahrten
    assert "Düsseldorf Hbf → Frankfurt(Main)Hbf (ICE 619)" in text
    assert "ICE 525" not in text


def test_b_geheimnis_liefert_nichts_von_a(welt):
    geheim_a = einschalten(welt, welt.a)
    geheim_b = einschalten(welt, welt.b)
    assert geheim_a != geheim_b
    von_b = entfaltet(abo(welt, welt.b.id, geheim_b).text)
    assert von_b.count("BEGIN:VEVENT") == 1 and ZUG_B in von_b
    for zug in ZUEGE_A:
        assert zug not in von_b
    # A's Geheimnis mit B's Id, und B's Geheimnis mit A's Id: beides 404
    assert (abo(welt, welt.b.id, geheim_a).status_code, abo(welt, welt.b.id, geheim_a).text) == NICHT_GEFUNDEN
    assert (abo(welt, welt.a.id, geheim_b).status_code, abo(welt, welt.a.id, geheim_b).text) == NICHT_GEFUNDEN


def test_falsches_und_fremdes_ergibt_dieselbe_404_und_legt_nichts_an(welt):
    geheim_a = einschalten(welt, welt.a)
    vorher = ordner_liste(welt)
    falsch = [
        (welt.a.id, "x" * 43),                    # richtige ID, falsches Geheimnis
        (welt.a.id, geheim_a[:-1]),                # fast richtig
        ("unbekannt", geheim_a),                  # unbekannte ID
        ("unbekannt", "x" * 43),
        ("%2E%2E", geheim_a),                     # ..
        ("x" * 65, geheim_a),                     # zu lang
        ("a%2Fb", geheim_a),                      # Pfadtrenner
        (welt.b.id, geheim_a),                    # fremde ID mit A's Geheimnis (B hat kein Abo)
    ]
    antworten = []
    for person_id, wert in falsch:
        antwort = welt.client.get(f"/kalender/{person_id}/{wert}.ics", follow_redirects=False)
        antworten.append((person_id, antwort.status_code, antwort.text))
    # Jeder Fall ist 404. Der Text ist unser 404, sobald der Pfad die Route trifft; ein Pfad mit
    # Schrägstrich in der ID trifft keine Route, dann kommt FastAPIs eigenes 404.
    assert all(status == 404 for _, status, _ in antworten), antworten
    treffer = [text for person_id, _, text in antworten if "%2F" not in person_id]
    assert treffer and set(treffer) == {"Not Found"}, treffer
    assert ordner_liste(welt) == vorher, "ein Abruf mit falscher ID hat einen Ordner angelegt"
    assert not (welt.basis / "nutzer" / "unbekannt").exists()


def test_person_ohne_abo_gibt_404(welt):
    """Ohne eingeschaltetes Abo: jedes Geheimnis ist 404, auch eines im richtigen Format."""
    einschalten(welt, welt.a)
    assert (abo(welt, welt.b.id, "A" * 43).status_code) == 404
    assert not (welt.basis / "nutzer" / welt.b.id / "kalender.token").exists()


def test_abruf_ohne_datei_legt_keine_datei_an(welt):
    assert abo(welt, welt.a.id, "A" * 43).status_code == 404
    assert not (welt.basis / "nutzer" / welt.a.id / "kalender.token").exists()


def test_abo_startet_keine_verspaetungspruefung(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    z = zugang(tmp_path, ENV)
    nutzer = Nutzer(tmp_path / "basis", verspaetungen=True)
    aufrufe = []
    monkeypatch.setattr(Api, "check", lambda self, jid: aufrufe.append(jid))
    app = create_app(None, token=TOKEN, port=8790, hosts=(HOST,), zugang=z, nutzer=nutzer)
    with TestClient(app, base_url=f"https://{HOST}") as client:
        anna, anna_cookie = anmelden(z, "anna")
        post(client, anna_cookie, "/import", files={"pdf": (TICKET_A.name, TICKET_A.read_bytes(), "application/pdf")})
        post(client, anna_cookie, "/kalenderabo/erneuern")
        geheim = (tmp_path / "basis" / "nutzer" / anna / "kalender.token").read_text(encoding="utf-8")
        nutzer.fuer(anna).arbeiter.warten()  # der Import startet selbst Prüfungen: erst abwarten
        aufrufe.clear()
        assert client.get(f"/kalender/{anna}/{geheim}.ics").status_code == 200
    assert aufrufe == []


def test_head_hat_keinen_inhalt(welt):
    geheim = einschalten(welt, welt.a)
    antwort = welt.client.head(f"/kalender/{welt.a.id}/{geheim}.ics")
    assert antwort.status_code == 200
    assert antwort.content == b""


def test_leeres_abo_ist_ein_gueltiger_leerer_kalender(welt):
    """Eine Person ohne Tickets, die das Abo eingeschaltet hat: 200 und keine Termine."""
    carl, carl_cookie = anmelden(welt.z, "carl")
    carl_person = types.SimpleNamespace(id=carl, cookie=carl_cookie)
    geheim = einschalten(welt, carl_person)
    antwort = abo(welt, carl, geheim)
    assert antwort.status_code == 200
    assert "BEGIN:VCALENDAR" in antwort.text and "END:VCALENDAR" in antwort.text
    assert "BEGIN:VEVENT" not in antwort.text


# ----------------------------------------------------------------- Inhalt


def test_keine_auftragsnummer_und_kein_nachweis_im_abo(welt):
    geheim = einschalten(welt, welt.a)
    text = entfaltet(abo(welt, welt.a.id, geheim).text)
    assert BESTELLUNG_A not in text
    assert "Auftragsnummer" not in text
    assert "Nachweis" not in text and ".pdf" not in text
    uids = re.findall(r"^UID:(.*)$", text, re.M)
    assert len(uids) == 2 and len(set(uids)) == 2
    assert all(BESTELLUNG_A not in uid for uid in uids)
    # Gegenprobe: der Download derselben Fristen nennt beides
    download = entfaltet(get(welt.client, welt.a.cookie, "/ics/alle.ics").text)
    assert BESTELLUNG_A in download and "Nachweis-PDF:" in download


def test_uid_ist_stabil(welt):
    geheim = einschalten(welt, welt.a)
    erster = re.findall(r"^UID:(.*)$", entfaltet(abo(welt, welt.a.id, geheim).text), re.M)
    zweiter = re.findall(r"^UID:(.*)$", entfaltet(abo(welt, welt.a.id, geheim).text), re.M)
    assert erster == zweiter


def test_abo_ereignis_ohne_auftragsnummer():
    view = {
        "idx": 1, "order_number": "900000000808", "origin": "Düsseldorf Hbf", "destination": "Frankfurt(Main)Hbf",
        "departure": "2026-08-14T23:28:00", "legs": [{"train": "ICE 619"}],
        "verdict": {"state": "reuse", "due": "2027-08-14", "due_kind": "vorrat", "action_date": "2027-07-15",
                    "reuse_until": "2027-08-14", "claim_kind": None, "claim_limit": None},
    }
    abo_e = calendar_ics.event(view, abo=True)
    download_e = calendar_ics.event(view)
    assert abo_e["date"] == download_e["date"] == date(2027, 7, 15)
    assert abo_e["title"] == download_e["title"]
    assert "900000000808" not in abo_e["uid"] and "900000000808" not in abo_e["description"]
    assert "Nachweis" not in abo_e["description"]
    assert "Auftragsnummer: 900000000808" in download_e["description"]


# ----------------------------------------------------------------- Verwaltung


def test_erneuern_macht_alte_adresse_tot(welt):
    alt = einschalten(welt, welt.a)
    assert abo(welt, welt.a.id, alt).status_code == 200
    antwort = post(welt.client, welt.a.cookie, "/kalenderabo/erneuern")
    assert antwort.status_code == 303
    neu = geheimnis(welt, welt.a)
    assert neu != alt
    assert abo(welt, welt.a.id, alt).status_code == 404
    assert abo(welt, welt.a.id, neu).status_code == 200


def test_datei_hat_modus_0600(welt):
    einschalten(welt, welt.a)
    pfad = welt.basis / "nutzer" / welt.a.id / "kalender.token"
    assert stat.S_IMODE(os.stat(pfad).st_mode) == 0o600
    post(welt.client, welt.a.cookie, "/kalenderabo/erneuern")
    assert stat.S_IMODE(os.stat(pfad).st_mode) == 0o600
    assert not (pfad.parent / "kalender.token.tmp").exists()


def test_beenden_macht_adresse_tot(welt):
    geheim = einschalten(welt, welt.a)
    antwort = post(welt.client, welt.a.cookie, "/kalenderabo/beenden")
    assert antwort.status_code == 303
    assert not (welt.basis / "nutzer" / welt.a.id / "kalender.token").exists()
    assert abo(welt, welt.a.id, geheim).status_code == 404
    seite = get(welt.client, welt.a.cookie, "/kalenderabo")
    assert "Abo einschalten" in seite.text


def test_ohne_eingeschaltetes_abo_ist_alles_404_und_seite_legt_nichts_an(welt):
    assert get(welt.client, welt.a.cookie, "/kalenderabo").status_code == 200
    assert not (welt.basis / "nutzer" / welt.a.id / "kalender.token").exists()
    assert abo(welt, welt.a.id, "B" * 43).status_code == 404


def test_verwaltung_zeigt_adresse_aus_der_oeffentlichen_adresse(welt):
    geheim = einschalten(welt, welt.a)
    seite = get(welt.client, welt.a.cookie, "/kalenderabo").text
    adresse = f"https://{HOST}/kalender/{welt.a.id}/{geheim}.ics"
    assert adresse in seite
    assert f"webcal://{HOST}/kalender/{welt.a.id}/{geheim}.ics" in seite
    assert "Alarme entfernen" in seite and "Google Kalender" in seite


def test_links_nur_gehostet(welt):
    assert "/kalenderabo" in get(welt.client, welt.a.cookie, "/").text
    assert 'href="/kalenderabo"' in get(welt.client, welt.a.cookie, "/alle").text


def test_verwaltung_ohne_sitzung_wird_abgewiesen(welt):
    assert welt.client.get("/kalenderabo", follow_redirects=False).status_code == 303
    for pfad in ("/kalenderabo/erneuern", "/kalenderabo/beenden"):
        antwort = welt.client.post(pfad, headers={"X-Ticketdepot-Token": TOKEN, "Origin": f"https://{HOST}"},
                                   follow_redirects=False)
        assert antwort.status_code == 401, pfad
    assert not (welt.basis / "nutzer" / welt.a.id / "kalender.token").exists()


def test_post_ohne_token_ist_403(welt):
    antwort = welt.client.post("/kalenderabo/erneuern", headers={"Cookie": f"ticketdepot_zugang={welt.a.cookie}",
                                                                 "Origin": f"https://{HOST}"},
                               follow_redirects=False)
    assert antwort.status_code == 403
    assert not (welt.basis / "nutzer" / welt.a.id / "kalender.token").exists()


# ----------------------------------------------------------------- Desktop


def test_desktop_hat_die_routen_nicht(tmp_path):
    api = Api(daten=tmp_path / "daten")
    app = create_app(api, token=TOKEN, port=8790, hosts=())
    with TestClient(app, base_url="http://127.0.0.1:8790") as client:
        assert client.get("/kalenderabo", follow_redirects=False).status_code == 404
        assert client.get("/kalender/irgendwer/geheimnis.ics").status_code == 404
        antwort = client.post("/kalenderabo/erneuern", headers={"X-Ticketdepot-Token": TOKEN,
                                                                "Origin": "http://127.0.0.1:8790"})
        assert antwort.status_code == 404
        seite = client.get("/").text
        assert "Kalender abonnieren" not in seite and "/kalenderabo" not in seite
    assert not (tmp_path / "daten" / "kalender.token").exists()
