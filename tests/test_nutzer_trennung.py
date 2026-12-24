"""Die Trennung der Personen auf dem Heimserver, gegnerisch geprüft (web/nutzer.py,
web/__init__.py, alle Routen aus seiten.py, aktionen.py, downloads.py, teilen.py).

Zwei angemeldete Personen: A (Anna, Ticket 900000000808, zwei Fahrten mit den IDs 1 und 2)
und B (Ben, Ticket 900000000101, eine Fahrt mit der ID 1). Aus Sicht von B wird geprüft,
dass nichts von A erreichbar ist. Die IDs sind je Datei fortlaufend, also hat B eine
eigene Fahrt 1; die Tests unterscheiden die Fälle.

Die Route-Tabellen unten sind das Verzeichnis: jede Route der App steht in genau einer.
Eine neue Route ohne Eintrag lässt test_jede_route_ist_eingeordnet fehlschlagen.

Kein Test spricht mit Pocket ID oder dem Netz: Sitzungen legt zugang in seinem Speicher an,
die Fristen sind auf ein festes Datum gesetzt, der Kalendereintrag und die Prüfung der
Verspätungen sind gestubbt (die Regeln selbst sind nicht Gegenstand dieser Datei).
Eine echte Lücke bekäme einen xfail(strict=True) mit Begründung; Produktionscode bleibt unverändert.
"""

import io
import re
import time
import types
import uuid
from datetime import date, datetime
from pathlib import Path

import pytest

pytest.importorskip("zugang")
from fastapi.routing import APIRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from starlette.routing import Mount  # noqa: E402

from ticketdepot import api as api_module  # noqa: E402
from ticketdepot import calendar_ics  # noqa: E402
from ticketdepot.api import Api  # noqa: E402
from ticketdepot.web import create_app  # noqa: E402
from ticketdepot.web.anmeldung import is_public, zugang  # noqa: E402
from ticketdepot.web.nutzer import Nutzer  # noqa: E402

TESTDATEN = Path(__file__).parent.parent / "testdaten"
TICKET_A = TESTDATEN / "Ticket_900000000808_14.08.2026__TEST_08_hin_und_rueck.pdf"
TICKET_B = TESTDATEN / "Ticket_900000000101_14.08.2026__TEST_01_puenktlich.pdf"
TICKET_B2 = TESTDATEN / "Ticket_900000000909_14.08.2026__TEST_09_unter_4_euro.pdf"
BESTELLUNG_A, ZUEGE_A = "900000000808", ("ICE 726", "ICE 619")
BESTELLUNG_B, ZUG_B = "900000000101", "ICE 525"
BESTELLUNG_B2 = "900000000909"
HOST = "tickets.example.test"
ENV = {
    "TICKETDEPOT_LOGIN": "pocket-id",
    "TICKETDEPOT_OIDC_ISSUER": "https://id.example.test",
    "TICKETDEPOT_OIDC_CLIENT_ID": "ticketdepot",
    "TICKETDEPOT_OIDC_CLIENT_SECRET": "secret",
    "TICKETDEPOT_PUBLIC_URL": f"https://{HOST}",
}
TOKEN = "test-token"

# ----------------------------------------------------------------- Route-Tabellen
# (Methode, Pfad). "MOUNT" für eingehängte Ordner. Pfade ohne ":int" im Platzhalter.

#: Braucht eine Fahrt-ID oder Ticketnummer: aus Sicht von B müssen A's Werte 4xx ergeben.
MIT_ID = {
    ("GET", "/fahrt/{journey_id}"),
    ("GET", "/fahrt/{journey_id}/antrag"),
    ("GET", "/ticket/{order_number}/loeschen"),
    ("POST", "/ticket/{order_number}/loeschen"),
    ("GET", "/ticket/{order_number}.pdf"),
    ("GET", "/proof/{journey_id}.pdf"),
    ("GET", "/evidence/{journey_id}.jpg"),
    ("GET", "/ics/{journey_id}.ics"),
    ("POST", "/fahrt/{journey_id}/antwort"),
    ("POST", "/fahrt/{journey_id}/wahl"),
    ("POST", "/fahrt/{journey_id}/meldung"),
    ("POST", "/fahrt/{journey_id}/vorrat"),
    ("POST", "/fahrt/{journey_id}/antwort-zuruecksetzen"),
    ("POST", "/fahrt/{journey_id}/genutzt"),
    ("POST", "/fahrt/{journey_id}/beantragt"),
    ("POST", "/fahrt/{journey_id}/nachweis/entfernen"),
    ("POST", "/fahrt/{journey_id}/angaben"),
    ("POST", "/fahrt/{journey_id}/nachweis"),
    ("POST", "/fahrt/{journey_id}/pruefen"),
}

#: Eigene Seiten und Aktionen ohne ID: sie zeigen oder ändern nur die Daten der angemeldeten Person.
OHNE_ID_MIT_DATEN = {
    ("GET", "/"),
    ("GET", "/import"),
    ("GET", "/info"),
    ("GET", "/alle"),
    ("GET", "/vorrat"),
    ("GET", "/beantragt"),
    ("GET", "/pruefen/status"),
    ("GET", "/ics/alle.ics"),
    ("POST", "/import"),
    ("POST", "/pruefen"),
    ("POST", "/teilen"),
    ("GET", "/kalenderabo"),  # Verwaltung des Abos: mit Anmeldung (web/kalenderabo.py)
    ("POST", "/kalenderabo/erneuern"),
    ("POST", "/kalenderabo/beenden"),
    # Mitteilungen (web/melde.py): jede Person nur mit ihrem eigenen Abo und Push-Datei
    ("GET", "/mitteilungen"),
    ("GET", "/push/schluessel"),
    ("POST", "/push/abo"),
    ("DELETE", "/push/abo"),
    ("POST", "/push/test"),
    ("GET", "/zusenden"),  # web/eingang.py; die Mail-Adresse gibt es nur mit Postfach
    ("POST", "/zusenden/schluessel/erneuern"),
    ("POST", "/zusenden/schluessel/beenden"),
}

#: Ohne Anmeldung, aber mit dem Geheimnis der Person im Pfad (web/kalenderabo.py). Unbekanntes
#: oder falsches Geheimnis ist 404; test_kalenderabo.py prüft das Verhalten.
OEFFENTLICH_MIT_GEHEIMNIS = {
    ("GET", "/kalender/{user_id}/{geheimnis}.ics"),
    ("HEAD", "/kalender/{user_id}/{geheimnis}.ics"),
}

#: Ohne Anmeldung, aber mit dem Schlüssel der Person im Kopf; test_zusenden.py prüft das Verhalten.
OEFFENTLICH_MIT_SCHLUESSEL = {("POST", "/eingang")}

#: Ohne Personendaten: öffentliche Pfade, Startseiten der Anmeldung (zugang), gefuehl-Hilfen, Ordner.
OHNE_PERSONENDATEN = {
    ("GET", "/healthz"),
    ("GET", "/api/ping"),
    ("GET", "/manifest.json"),
    ("GET", "/manifest.webmanifest"),
    ("GET", "/sw.js"),
    ("GET", "/gefuehl/offline"),
    ("POST", "/gefuehl/praeferenz"),
    ("GET", "/einrichten"),
    ("POST", "/einrichten"),
    ("GET", "/anmeldung"),
    ("POST", "/anmeldung"),
    ("POST", "/abmelden"),
    ("GET", "/auth/login"),
    ("GET", "/auth/callback"),
    ("MOUNT", "/gefuehl/static"),
    ("MOUNT", "/statisch"),
    ("MOUNT", "/statisch/melden"),  # melden.js und sw-push.js: öffentliche Skriptdateien
    ("MOUNT", "/icons"),
}

TABELLEN = MIT_ID | OHNE_ID_MIT_DATEN | OHNE_PERSONENDATEN | OEFFENTLICH_MIT_GEHEIMNIS | OEFFENTLICH_MIT_SCHLUESSEL

#: Form-Inhalte für die Aktionen mit Fahrt-ID, damit die Prüfung der Felder nicht vorher greift.
FORMULAR = {
    "/fahrt/{journey_id}/antwort": {"data": {"ridden": "ja"}},
    "/fahrt/{journey_id}/wahl": {"data": {"choice": "vorrat"}},
    "/fahrt/{journey_id}/meldung": {"data": {"was": "ausfall"}},
    "/fahrt/{journey_id}/angaben": {"data": {"notes": "von fremd"}},
}


def normal(pfad: str) -> str:
    return re.sub(r"\{(\w+):\w+\}", r"{\1}", pfad)


def routen(app) -> set[tuple[str, str]]:
    """Every route of the app, the ones of included routers too (FastAPI's _IncludedRouter)."""
    gefunden: set[tuple[str, str]] = set()

    def gehe(liste):
        for r in liste:
            if type(r).__name__ == "_IncludedRouter":
                gehe(r.original_router.routes)
            elif isinstance(r, APIRoute):
                gefunden.update((m, normal(r.path)) for m in r.methods)
            elif isinstance(r, Mount):
                gefunden.add(("MOUNT", normal(r.path)))

    gehe(app.routes)
    return gefunden


# ----------------------------------------------------------------- Helfer


def anmelden(z, sub: str) -> tuple[str, str]:
    """(user_id, session cookie) of a person in the app group. zugang makes the id (uuid4)."""
    user = z.store.add_user(sub, None, ("user",), external_id=sub)
    now = time.time()
    return user, z.store.create_session(user, ["app-ticketdepot-user"], now + 3600, now)


def get(client, cookie, path):
    return client.get(path, headers={"Cookie": f"ticketdepot_zugang={cookie}"}, follow_redirects=False)


def post(client, cookie, path, **kwargs):
    return client.post(path, headers={"Cookie": f"ticketdepot_zugang={cookie}", "X-Ticketdepot-Token": TOKEN,
                                      "Origin": f"https://{HOST}"}, follow_redirects=False, **kwargs)


def jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buf, "JPEG")
    return buf.getvalue()


def stand(nutzer, person: str) -> dict:
    """What a person sees in their own data: the overview, for before/after comparisons."""
    return nutzer.fuer(person).api.overview()


@pytest.fixture(autouse=True)
def festes_heute(monkeypatch):
    """Fristen und Listen hängen vom Datum ab: ein festes Datum macht die Tests gleich."""
    monkeypatch.setattr(api_module, "_now", lambda: datetime(2026, 8, 16, 12, 0))


@pytest.fixture(autouse=True)
def kalendereintrag(monkeypatch):
    """Jede Fahrt hat einen Kalendereintrag, damit die .ics-Dateien Inhalt haben. Welche Frist
    gilt, ist nicht Gegenstand dieser Tests; wichtig ist nur, wessen Eintrag wo landet."""
    def ereignis(ansicht):
        return {"uid": f"{ansicht['order_number']}-{ansicht['idx']}@test", "kind": "claim",
                "date": date(2026, 8, 20), "title": f"Frist {ansicht['order_number']}",
                "description": f"Auftragsnummer: {ansicht['order_number']}"}

    monkeypatch.setattr(calendar_ics, "event", ereignis)


@pytest.fixture
def welt(tmp_path, monkeypatch):
    """A hat TICKET_A (Fahrten 1 und 2) mit einem Nachweis auf Fahrt 1; B hat TICKET_B (Fahrt 1)."""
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
        antwort = post(client, anna_cookie, "/fahrt/1/nachweis", files={"bild": ("n.jpg", jpeg(), "image/jpeg")})
        assert antwort.status_code == 303, antwort.text
        yield types.SimpleNamespace(
            app=app, client=client, z=z, nutzer=nutzer, tmp=tmp_path,
            a=types.SimpleNamespace(id=anna, cookie=anna_cookie),
            b=types.SimpleNamespace(id=ben, cookie=ben_cookie),
        )


def ids(welt, person: str) -> set[int]:
    return {j["id"] for j in stand(welt.nutzer, person)["journeys"]}


def fremde_ids(welt) -> list[int]:
    """A's Fahrt-IDs, die B nicht hat: nur an denen ist ein 404 für B ein echter Test."""
    fremd = sorted(ids(welt, welt.a.id) - ids(welt, welt.b.id))
    assert fremd, "Test ohne Aussagekraft: B hat alle IDs von A"
    return fremd


def fuellen(welt, pfad: str) -> str:
    return pfad.replace("{journey_id}", str(fremde_ids(welt)[0])).replace("{order_number}", BESTELLUNG_A)


# ----------------------------------------------------------------- Tests


def test_jede_route_ist_eingeordnet(welt):
    """Neue Route ohne Eintrag: rot. Eintrag ohne Route: rot."""
    gefunden = routen(welt.app)
    assert gefunden - TABELLEN == set(), "Route ohne Eintrag in den Tabellen (Zugriff prüfen, dann eintragen)"
    assert TABELLEN - gefunden == set(), "Eintrag in den Tabellen ohne Route"
    assert not (MIT_ID & OHNE_ID_MIT_DATEN) and not (MIT_ID & OHNE_PERSONENDATEN)
    assert not (OHNE_ID_MIT_DATEN & OHNE_PERSONENDATEN)


def test_eigene_daten_sind_da(welt):
    """Gegenprobe: die Prüfungen unten sind nur aussagekräftig, wenn die Routen sonst etwas liefern."""
    assert 'href="/fahrt/2"' in get(welt.client, welt.a.cookie, "/alle").text
    assert 'href="/fahrt/1"' in get(welt.client, welt.b.cookie, "/alle").text
    assert BESTELLUNG_A in get(welt.client, welt.a.cookie, "/fahrt/1").text
    assert ZUEGE_A[0] in get(welt.client, welt.a.cookie, "/fahrt/1").text
    assert BESTELLUNG_B in get(welt.client, welt.b.cookie, "/fahrt/1").text
    assert ZUG_B in get(welt.client, welt.b.cookie, "/fahrt/1").text
    assert get(welt.client, welt.a.cookie, "/ticket/900000000808.pdf").status_code == 200
    assert get(welt.client, welt.a.cookie, "/evidence/1.jpg").status_code == 200
    assert "900000000808" in get(welt.client, welt.a.cookie, "/ics/alle.ics").text
    assert get(welt.client, welt.b.cookie, "/ticket/900000000101.pdf").status_code == 200


@pytest.mark.parametrize("pfad", ["/", "/alle", "/vorrat", "/beantragt", "/fahrt/1"])
def test_seiten_von_b_enthalten_nichts_von_a(welt, pfad):
    """Item 1: Ticketnummer, Zugnamen und A's Fahrt-IDs fehlen im HTML von B."""
    html = get(welt.client, welt.b.cookie, pfad).text
    assert BESTELLUNG_A not in html
    for zug in ZUEGE_A:
        assert zug not in html
    for jid in fremde_ids(welt):
        assert f'/fahrt/{jid}"' not in html and f"/fahrt/{jid}/" not in html


@pytest.mark.parametrize(("methode", "pfad"), sorted(MIT_ID))
def test_fremde_nummer_ergibt_4xx(welt, methode, pfad):
    """Item 2 und 3: B greift mit A's Fahrt-ID oder Ticketnummer zu. Antwort 4xx, ohne Inhalt von A,
    und A's Daten bleiben gleich."""
    vorher = stand(welt.nutzer, welt.a.id)
    url = fuellen(welt, pfad)
    if methode == "GET":
        antwort = get(welt.client, welt.b.cookie, url)
    else:
        antwort = post(welt.client, welt.b.cookie, url, **FORMULAR.get(pfad, {}),
                       **({"files": {"bild": ("n.jpg", jpeg(), "image/jpeg")}} if pfad.endswith("/nachweis") else {}))
    assert 400 <= antwort.status_code < 500, (methode, url, antwort.status_code)
    assert BESTELLUNG_A not in antwort.text
    assert stand(welt.nutzer, welt.a.id) == vorher


def test_kalender_gesamtliste_von_b_enthaelt_a_nicht(welt):
    """Item 3: die Liste aller Fristen von B hat B's Fahrt, nicht A's."""
    kalender = get(welt.client, welt.b.cookie, "/ics/alle.ics")
    assert kalender.status_code == 200
    assert BESTELLUNG_B.encode() in kalender.content
    assert BESTELLUNG_A.encode() not in kalender.content


def test_gleiche_fahrt_id_liefert_nur_eigenes(welt):
    """Item 4: A und B haben beide Fahrt 1. B's /fahrt/1 zeigt B's Fahrt; B's Zugriff auf die
    Dateien zur 1 bekommt nicht A's Nachweis und nicht A's Kalendereintrag."""
    assert 1 in ids(welt, welt.a.id) and 1 in ids(welt, welt.b.id)
    seite = get(welt.client, welt.b.cookie, "/fahrt/1").text
    assert ZUG_B in seite and BESTELLUNG_A not in seite
    assert get(welt.client, welt.a.cookie, "/fahrt/1").status_code == 200
    assert BESTELLUNG_A in get(welt.client, welt.a.cookie, "/fahrt/1").text
    assert get(welt.client, welt.b.cookie, "/evidence/1.jpg").status_code == 404
    kalender = get(welt.client, welt.b.cookie, "/ics/1.ics")
    assert kalender.status_code == 200 and BESTELLUNG_A.encode() not in kalender.content


def test_b_aendert_fahrt_1_nicht_a_fahrt_1(welt):
    """Item 4: B's Änderungen an seiner Fahrt 1 erreichen A's Fahrt 1 nicht."""
    vorher = stand(welt.nutzer, welt.a.id)
    assert post(welt.client, welt.b.cookie, "/fahrt/1/angaben", data={"notes": "von B"}).status_code == 303
    assert post(welt.client, welt.b.cookie, "/fahrt/1/antwort", data={"ridden": "nein"}).status_code == 303
    assert "von B" in get(welt.client, welt.b.cookie, "/fahrt/1").text
    assert "von B" not in get(welt.client, welt.a.cookie, "/fahrt/1").text
    assert stand(welt.nutzer, welt.a.id) == vorher


def test_teilen_landet_bei_b(welt):
    """Item 5: ein Upload von B (Teilen-Schnittstelle) landet in B's Ordner, A's Liste bleibt."""
    vorher = stand(welt.nutzer, welt.a.id)
    antwort = post(welt.client, welt.b.cookie, "/teilen",
                   files={"pdf": (TICKET_B2.name, TICKET_B2.read_bytes(), "application/pdf")})
    assert antwort.status_code == 200 and "importiert" in antwort.text
    assert BESTELLUNG_B2 in [j["order_number"] for j in stand(welt.nutzer, welt.b.id)["journeys"]]
    assert stand(welt.nutzer, welt.a.id) == vorher


def test_dateien_liegen_je_person(welt):
    """Item 6: A's PDFs und Nachweise nur unter nutzer/<A>, nichts von A unter nutzer/<B>,
    und im Wurzelordner entsteht nichts (kein ticketdepot.sqlite, pdfs/, evidence/)."""
    basis = welt.tmp / "basis"
    a_ordner, b_ordner = basis / "nutzer" / welt.a.id, basis / "nutzer" / welt.b.id
    post(welt.client, welt.b.cookie, "/teilen", files={"pdf": (TICKET_B2.name, TICKET_B2.read_bytes(), "application/pdf")})
    post(welt.client, welt.b.cookie, f"/ticket/{BESTELLUNG_A}/loeschen")

    assert sorted(p.name for p in (a_ordner / "pdfs").iterdir()) == [f"{BESTELLUNG_A}.pdf"]
    assert sorted(p.name for p in (a_ordner / "evidence").iterdir()) == ["1.jpg"]
    assert sorted(p.name for p in (b_ordner / "pdfs").iterdir()) == [f"{BESTELLUNG_B}.pdf", f"{BESTELLUNG_B2}.pdf"]
    assert sorted(p.name for p in (b_ordner / "evidence").iterdir()) == []
    for wurzel in (basis, welt.tmp / "data"):
        for name in ("ticketdepot.sqlite", "pdfs", "evidence"):
            assert not (wurzel / name).exists(), wurzel / name


@pytest.mark.parametrize(("methode", "pfad"), sorted(m for m in TABELLEN if m[0] != "MOUNT"))
def test_ohne_sitzung_keine_daten(welt, methode, pfad):
    """Item 7: jede Route außer den öffentlichen verlangt eine Anmeldung und gibt ohne sie
    keine Daten. Öffentlich sind nur die Pfade aus anmeldung.py (is_public)."""
    url = fuellen(welt, pfad)
    if is_public(url):
        pytest.skip("öffentlicher Pfad, ohne Personendaten")
    antwort = welt.client.request(methode, url, headers={"X-Ticketdepot-Token": TOKEN, "Origin": f"https://{HOST}"},
                                  follow_redirects=False)
    assert antwort.status_code in (303, 401, 403), (methode, url, antwort.status_code)
    assert BESTELLUNG_A not in antwort.text and BESTELLUNG_B not in antwort.text


@pytest.mark.parametrize("cookie", ["ohne-rolle", "../../etwas"])
def test_sitzung_ohne_rolle_user_wird_abgewiesen(welt, cookie):
    """Item 7: ein gültiges Cookie ohne die Gruppe app-ticketdepot-user (also ohne Rolle user)
    und ein erfundenes Cookie werden abgewiesen."""
    if cookie == "ohne-rolle":
        carl = welt.z.store.add_user("carl", None, (), external_id="carl")
        now = time.time()
        cookie = welt.z.store.create_session(carl, [], now + 3600, now)
    for pfad in ("/", "/alle", f"/fahrt/{fremde_ids(welt)[0]}"):
        antwort = get(welt.client, cookie, pfad)
        assert antwort.status_code == 303, pfad
        assert "/auth/login" in antwort.headers["location"]
        assert BESTELLUNG_A not in antwort.text


def test_nutzerordner_und_id_kommen_von_zugang(welt):
    """Item 9: der Ordner heißt wie die von zugang vergebene ID (uuid4). Ein Cookie kann keine ID
    wählen: es wird als Sitzung gesucht, nicht als Ordnername benutzt (Pfadausbruch mit ../ ist
    in test_nutzer_register.py abgedeckt)."""
    assert uuid.UUID(welt.a.id).version == 4
    assert welt.nutzer.fuer(welt.a.id).api.daten == welt.tmp / "basis" / "nutzer" / welt.a.id
    assert get(welt.client, "../../" + welt.a.id, "/alle").status_code == 303


def test_pruefung_von_a_laeuft_nicht_fuer_b(tmp_path, monkeypatch):
    """Item 8: A startet eine Prüfung, B's Arbeiter bleibt bei 0/0. Netz ist aus: Api.check ist gestubbt."""
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    z = zugang(tmp_path, ENV)
    nutzer = Nutzer(tmp_path / "basis", verspaetungen=True)
    aufrufe = []
    monkeypatch.setattr(Api, "check", lambda self, jid: aufrufe.append((self.daten.name, jid)))
    app = create_app(None, token=TOKEN, port=8790, hosts=(HOST,), zugang=z, nutzer=nutzer)
    with TestClient(app, base_url=f"https://{HOST}") as client:
        anna, anna_cookie = anmelden(z, "anna")
        ben, ben_cookie = anmelden(z, "ben")
        assert post(client, anna_cookie, "/import", files={"pdf": (TICKET_A.name, TICKET_A.read_bytes(),
                                                                   "application/pdf")}).status_code == 200
        assert post(client, anna_cookie, "/fahrt/1/pruefen").status_code == 303
        nutzer.fuer(anna).arbeiter.warten()
        assert aufrufe and all(name == anna for name, _ in aufrufe)
        assert nutzer.fuer(anna).arbeiter.status()["gesamt"] >= 1
        status_b = nutzer.fuer(ben).arbeiter.status()
        assert status_b == {"laeuft": False, "fertig": 0, "gesamt": 0, "fehler": 0, "runde": 0}
        assert get(client, ben_cookie, "/pruefen/status").status_code == 200


def test_ohne_eigene_anmeldung_kein_zugriff_auf_fremde_id(tmp_path, monkeypatch):
    """Item 9 (Registerebene): Nutzer.fuer() lehnt jede ID ab, die kein gültiger Ordnername ist,
    bevor etwas angelegt wird. Hier nur die Gegenprobe über das Register."""
    nutzer = Nutzer(tmp_path / "basis")
    for kaputt in ("../x", "a/b", "", "x" * 65):
        with pytest.raises(ValueError):
            nutzer.fuer(kaputt)
    assert not (tmp_path / "basis" / "nutzer").exists()
