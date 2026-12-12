"""Push-Mitteilungen auf dem Heimserver (web/melde.py, melden): Trennung, CSRF, Wiederholung,
Bündelung, Desktop ohne Push.

`melden.senden.senden` ist ersetzt: es wird nichts gesendet, kein Netz. Die Verspaetungen holt der
Test nicht (Arbeiter aus); `Api.overview` liefert feste Fahrten je Person.
"""

import sqlite3
import time
import types
from datetime import datetime
from pathlib import Path

import pytest

pytest.importorskip("zugang")
pytest.importorskip("melden")
from fastapi.testclient import TestClient  # noqa: E402

from ticketdepot.api import Api  # noqa: E402
from ticketdepot.web import create_app, melde  # noqa: E402
from ticketdepot.web.anmeldung import zugang  # noqa: E402
from ticketdepot.web.nutzer import Nutzer  # noqa: E402
from ticketdepot.web.sicherheit import StartRefused  # noqa: E402

HOST = "tickets.example.org"  # `.test` zählt als lokal: der Kontakt für den Push-Dienst wäre ungültig
ENV = {
    "TICKETDEPOT_LOGIN": "pocket-id",
    "TICKETDEPOT_OIDC_ISSUER": "https://id.example.test",
    "TICKETDEPOT_OIDC_CLIENT_ID": "ticketdepot",
    "TICKETDEPOT_OIDC_CLIENT_SECRET": "secret",
    "TICKETDEPOT_PUBLIC_URL": f"https://{HOST}",
}
TOKEN = "test-token"
COOKIE = "ticketdepot_zugang"
EIGENER_ORIGIN = {"Origin": f"https://{HOST}"}
ENDPUNKT_A = "https://push.example.net/geraet/anna"
ENDPUNKT_B = "https://push.example.net/geraet/ben"
ANMELDUNG_A = {"endpoint": ENDPUNKT_A, "keys": {"p256dh": "BPlatzhalterA", "auth": "AuthA"}}
ANMELDUNG_B = {"endpoint": ENDPUNKT_B, "keys": {"p256dh": "BPlatzhalterB", "auth": "AuthB"}}

#: Die Fahrten je Person (Ordnername = Nutzer-ID), wie Api.overview sie liefert.
FAHRTEN: dict[str, list[dict]] = {}
#: Was senden() antwortet; die Tests setzen es um, wenn der Dienst ablehnt.
ANNAHME = [True]


def fahrt(id_, order, state, *, idx=1, origin="Berlin Hbf", destination="München Hbf", **verdict):
    return {"id": id_, "idx": idx, "order_number": order, "origin": origin,
            "destination": destination, "verdict": {"state": state, **verdict}}


def anmelden(z, sub: str) -> tuple[str, str]:
    user = z.store.add_user(sub, None, ("user",), external_id=sub)
    now = time.time()
    return user, z.store.create_session(user, ["app-ticketdepot-user"], now + 3600, now)


def post_abo(client, cookie, anmeldung, origin=EIGENER_ORIGIN, **kwargs):
    kopf = {"Cookie": f"{COOKIE}={cookie}", **(origin or {})}
    return client.post("/push/abo", json=anmeldung, headers=kopf, follow_redirects=False, **kwargs)


@pytest.fixture
def welt(tmp_path, monkeypatch):
    """A (Anna) und B (Ben), beide angemeldet; Senden und Fahrten sind ersetzt."""
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    z = zugang(tmp_path, ENV)
    nutzer = Nutzer(tmp_path / "basis")
    app = create_app(None, token=TOKEN, port=8790, hosts=(HOST,), zugang=z, nutzer=nutzer)
    gesendet: list[tuple[str, dict]] = []

    def senden_falsch(con, abo, nutzlast, *, schluessel, kontakt):
        gesendet.append((abo["endpunkt"], nutzlast))
        return ANNAHME[0]

    monkeypatch.setattr(melde, "senden", senden_falsch)
    monkeypatch.setattr(Api, "overview", lambda self: {"journeys": FAHRTEN.get(self.daten.name, [])})
    FAHRTEN.clear()
    ANNAHME[0] = True
    with TestClient(app, base_url=f"https://{HOST}") as client:
        anna, anna_cookie = anmelden(z, "anna")
        ben, ben_cookie = anmelden(z, "ben")
        nutzer.fuer(anna)  # der Ordner und die Datenbank der Person (wie beim ersten Aufruf)
        nutzer.fuer(ben)
        yield types.SimpleNamespace(
            app=app, client=client, z=z, nutzer=nutzer, tmp=tmp_path, gesendet=gesendet,
            a=types.SimpleNamespace(id=anna, cookie=anna_cookie),
            b=types.SimpleNamespace(id=ben, cookie=ben_cookie),
        )


def tage_db(welt, person) -> Path:
    return welt.nutzer.basis / "nutzer" / person.id / melde.DATEI


def abos_in(welt, person) -> list[str]:
    if not tage_db(welt, person).is_file():
        return []
    with sqlite3.connect(tage_db(welt, person)) as con:
        return [z[0] for z in con.execute("SELECT endpunkt FROM push_abo ORDER BY id")]


def gemeldet_in(welt, person) -> list[str]:
    if not tage_db(welt, person).is_file():
        return []
    with sqlite3.connect(tage_db(welt, person)) as con:
        return [z[0] for z in con.execute("SELECT kennung FROM gemeldet ORDER BY kennung")]


def lauf(welt):
    return melde.tagesrunde(welt.nutzer, f"https://{HOST}")


# ----------------------------------------------------------------- Anmeldung und CSRF


def test_abo_ohne_origin_ist_403(welt):
    antwort = post_abo(welt.client, welt.a.cookie, ANMELDUNG_A, origin=None)
    assert antwort.status_code == 403


def test_abo_mit_fremdem_origin_ist_403(welt):
    antwort = post_abo(welt.client, welt.a.cookie, ANMELDUNG_A,
                       origin={"Origin": "https://evil.example.com"})
    assert antwort.status_code == 403


def test_abo_mit_eigenem_origin_ohne_token_geht(welt):
    antwort = post_abo(welt.client, welt.a.cookie, ANMELDUNG_A)
    assert antwort.status_code == 204, antwort.text
    assert abos_in(welt, welt.a) == [ENDPUNKT_A]


def test_abo_ohne_sitzung_ist_401(welt):
    antwort = post_abo(welt.client, None, ANMELDUNG_A)
    assert antwort.status_code == 401


def test_seite_ohne_sitzung_geht_zur_anmeldung(welt):
    antwort = welt.client.get("/mitteilungen", follow_redirects=False)
    assert antwort.status_code == 303
    assert "/auth/login" in antwort.headers["location"]


def test_anderer_schreibweg_braucht_weiter_den_token(welt):
    """Die Ausnahme gilt nur für /push/abo und /push/test: alles andere bleibt bei Token."""
    antwort = welt.client.post("/pruefen", headers={"Cookie": f"{COOKIE}={welt.a.cookie}", **EIGENER_ORIGIN},
                               follow_redirects=False)
    assert antwort.status_code == 403


def test_test_senden_ohne_origin_ist_403(welt):
    antwort = welt.client.post("/push/test", headers={"Cookie": f"{COOKIE}={welt.a.cookie}"},
                               follow_redirects=False)
    assert antwort.status_code == 403


def test_loeschen_braucht_eigenen_origin(welt):
    post_abo(welt.client, welt.a.cookie, ANMELDUNG_A)
    fremd = welt.client.request("DELETE", "/push/abo", json={"endpoint": ENDPUNKT_A},
                                headers={"Cookie": f"{COOKIE}={welt.a.cookie}",
                                         "Origin": "https://evil.example.com"})
    assert fremd.status_code == 403
    eigen = welt.client.request("DELETE", "/push/abo", json={"endpoint": ENDPUNKT_A},
                                headers={"Cookie": f"{COOKIE}={welt.a.cookie}", **EIGENER_ORIGIN})
    assert eigen.status_code == 204
    assert abos_in(welt, welt.a) == []


def test_sw_js_hat_push_und_offline(welt):
    text = welt.client.get("/sw.js").text
    assert 'addEventListener("push"' in text
    assert 'addEventListener("notificationclick"' in text
    assert 'addEventListener("fetch"' in text  # die Offline-Seite bleibt


# ----------------------------------------------------------------- Trennung


def test_abos_landen_je_person(welt):
    post_abo(welt.client, welt.a.cookie, ANMELDUNG_A)
    post_abo(welt.client, welt.b.cookie, ANMELDUNG_B)
    assert abos_in(welt, welt.a) == [ENDPUNKT_A]
    assert abos_in(welt, welt.b) == [ENDPUNKT_B]


def test_b_bekommt_nie_as_fahrt(welt):
    FAHRTEN[welt.a.id] = [fahrt(1, "900000000808", "claim", amount_eur=12.5, claim_kind="entschaedigung",
                                origin="Hamburg Hbf", destination="Köln Hbf")]
    FAHRTEN[welt.b.id] = [fahrt(7, "900000000101", "ask", origin="Stuttgart Hbf", destination="Ulm Hbf")]
    post_abo(welt.client, welt.a.cookie, ANMELDUNG_A)
    post_abo(welt.client, welt.b.cookie, ANMELDUNG_B)

    lauf(welt)

    an_a = [n for e, n in welt.gesendet if e == ENDPUNKT_A]
    an_b = [n for e, n in welt.gesendet if e == ENDPUNKT_B]
    assert len(an_a) == 1 and len(an_b) == 1
    assert "Hamburg" in an_a[0]["text"] and "Stuttgart" not in str(an_a)
    assert "Stuttgart" in an_b[0]["text"] and "Hamburg" not in str(an_b)
    assert an_a[0]["url"] == "/fahrt/1" and an_b[0]["url"] == "/fahrt/7"


def test_nur_wer_ein_abo_hat_wird_geprueft(welt):
    FAHRTEN[welt.b.id] = [fahrt(1, "900000000101", "claim")]  # B hat kein Abo
    lauf(welt)
    assert welt.gesendet == []
    assert not tage_db(welt, welt.b).exists()  # nichts angelegt


def test_fehler_bei_einer_person_stoppt_nicht(welt, monkeypatch):
    FAHRTEN[welt.a.id] = [fahrt(1, "900000000808", "claim")]
    FAHRTEN[welt.b.id] = [fahrt(1, "900000000101", "claim")]
    post_abo(welt.client, welt.a.cookie, ANMELDUNG_A)
    post_abo(welt.client, welt.b.cookie, ANMELDUNG_B)
    echt = melde._person

    def kaputt(eintrag, basis, url):
        if eintrag.api.daten.name == welt.a.id:
            raise RuntimeError("Absturz bei Anna")
        return echt(eintrag, basis, url)

    monkeypatch.setattr(melde, "_person", kaputt)
    assert lauf(welt) == 1
    assert [e for e, _ in welt.gesendet] == [ENDPUNKT_B]


# ----------------------------------------------------------------- Wiederholung und Bündelung


def test_gemeldetes_kommt_nicht_erneut(welt):
    FAHRTEN[welt.a.id] = [fahrt(1, "900000000808", "claim")]
    post_abo(welt.client, welt.a.cookie, ANMELDUNG_A)
    lauf(welt)
    lauf(welt)
    assert len(welt.gesendet) == 1
    assert gemeldet_in(welt, welt.a) == ["900000000808|1|anspruch"]


def test_fehlschlag_wird_wiederholt(welt):
    FAHRTEN[welt.a.id] = [fahrt(1, "900000000808", "ask")]
    post_abo(welt.client, welt.a.cookie, ANMELDUNG_A)
    ANNAHME[0] = False
    lauf(welt)
    assert gemeldet_in(welt, welt.a) == []  # nicht angenommen: nicht gemerkt

    ANNAHME[0] = True
    lauf(welt)
    assert len(welt.gesendet) == 2
    assert gemeldet_in(welt, welt.a) == ["900000000808|1|frage"]


def test_alles_neue_einer_person_in_einer_mitteilung(welt):
    FAHRTEN[welt.a.id] = [
        fahrt(1, "900000000808", "claim", idx=1, amount_eur=8.0, claim_kind="erstattung"),
        fahrt(2, "900000000808", "claim", idx=2, amount_eur=25.0, claim_kind="entschaedigung"),
        fahrt(3, "900000000909", "ask", idx=1),
    ]
    post_abo(welt.client, welt.a.cookie, ANMELDUNG_A)
    lauf(welt)
    assert len(welt.gesendet) == 1
    nutzlast = welt.gesendet[0][1]
    assert nutzlast["url"] == "/"  # mehrere: die Startseite
    assert nutzlast["text"].count("\n") == 2
    assert "Erstattung 8,00 €" in nutzlast["text"]
    assert "Entschädigung 25,00 €" in nutzlast["text"]
    assert "900000000808" not in str(nutzlast) and "900000000909" not in str(nutzlast)  # keine Auftragsnummer
    assert sorted(gemeldet_in(welt, welt.a)) == [
        "900000000808|1|anspruch", "900000000808|2|anspruch", "900000000909|1|frage"]


def test_eine_fahrt_verweist_auf_ihre_seite(welt):
    FAHRTEN[welt.a.id] = [fahrt(42, "900000000808", "claim", amount_eur=12.5, claim_kind="entschaedigung")]
    post_abo(welt.client, welt.a.cookie, ANMELDUNG_A)
    lauf(welt)
    nutzlast = welt.gesendet[0][1]
    assert nutzlast["url"] == "/fahrt/42"
    assert nutzlast["titel"] == "Anspruch gefunden"
    assert nutzlast["text"] == "Berlin Hbf – München Hbf: Entschädigung 12,50 €"


# ----------------------------------------------------------------- Desktop und Lauf


def test_desktop_hat_keine_push_wege(tmp_path):
    app = create_app(Api(daten=tmp_path / "desktop"), token=TOKEN, port=8775)
    pfade = {getattr(r, "path", "") for r in app.routes}
    assert not any(p.startswith(("/push", "/mitteilungen", "/statisch/melden")) for p in pfade)


def test_uhrzeit_im_format(tmp_path):
    nutzer = Nutzer(tmp_path)
    with pytest.raises(StartRefused):
        melde.Taeglich(nutzer, f"https://{HOST}", zeit="25:00")
    with pytest.raises(StartRefused):
        melde.Taeglich(nutzer, f"https://{HOST}", zeit="neun")
    melde.Taeglich(nutzer, f"https://{HOST}", zeit="7:05")  # eine Ziffer ist recht


def test_taeglich_holt_nach_und_endet(tmp_path, monkeypatch):
    laeufe = []
    monkeypatch.setattr(melde, "tagesrunde", lambda nutzer, url: laeufe.append(url) or 0)
    tz = melde.ZEITZONE
    t = melde.Taeglich(Nutzer(tmp_path), f"https://{HOST}", zeit="09:00",
                       jetzt=lambda: datetime(2026, 8, 16, 10, 0, tzinfo=tz))
    t.starten()
    for _ in range(100):  # bis zu 2 s: der Nachlauf läuft gleich beim Start
        if laeufe:
            break
        time.sleep(0.02)
    t.beenden()
    assert laeufe == [f"https://{HOST}"]
    assert not t._thread.is_alive()


def test_taeglich_wartet_bis_zur_uhrzeit(tmp_path, monkeypatch):
    laeufe = []
    monkeypatch.setattr(melde, "tagesrunde", lambda nutzer, url: laeufe.append(url) or 0)
    tz = melde.ZEITZONE
    t = melde.Taeglich(Nutzer(tmp_path), f"https://{HOST}", zeit="09:00",
                       jetzt=lambda: datetime(2026, 8, 16, 8, 0, tzinfo=tz))
    t.starten()
    time.sleep(0.2)
    assert laeufe == []  # noch vor 09:00: kein Lauf
    t.beenden()
    assert not t._thread.is_alive()


def test_seite_zeigt_den_block_und_das_skript(welt):
    antwort = welt.client.get("/mitteilungen", headers={"Cookie": f"{COOKIE}={welt.a.cookie}"})
    assert antwort.status_code == 200
    assert 'data-praefix="/push"' in antwort.text
    assert "/statisch/melden/melden.js?v=" in antwort.text
    assert "Anspruch" in antwort.text  # der Text der App, nicht der Standard der Bibliothek
    assert 'href="/mitteilungen"' in antwort.text  # der Eintrag im Kontomenü, auf jeder Seite
    skript = welt.client.get("/statisch/melden/melden.js")
    assert skript.status_code == 200 and "serviceWorker" in skript.text
