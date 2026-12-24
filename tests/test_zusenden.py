"""Tickets zusenden auf dem Heimserver: per Mail (web/postfach.py, mit einem Postfach aus dem
Speicher, kein Netz) und per POST /eingang (web/eingang.py). Zwei Personen wie in
test_kalenderabo.py; alle Adressen sind erfunden.
"""

import imaplib
import logging
import re
import ssl
import time
import types
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

import pytest

pytest.importorskip("zugang")
from fastapi.testclient import TestClient  # noqa: E402

from ticketdepot import api as api_module  # noqa: E402
from ticketdepot.api import Api  # noqa: E402
from ticketdepot.web import create_app, eingang, postfach  # noqa: E402
from ticketdepot.web.anmeldung import zugang  # noqa: E402
from ticketdepot.web.nutzer import Nutzer  # noqa: E402
from ticketdepot.web.sicherheit import StartRefused  # noqa: E402

TESTDATEN = Path(__file__).parent.parent / "testdaten"
PDF_1 = (TESTDATEN / "Ticket_900000000101_14.08.2026__TEST_01_puenktlich.pdf").read_bytes()
PDF_2 = (TESTDATEN / "Ticket_900000000202_14.08.2026__TEST_02_wiederverwendbar.pdf").read_bytes()
HOST = "tickets.example.test"
ENV = {
    "TICKETDEPOT_LOGIN": "pocket-id",
    "TICKETDEPOT_OIDC_ISSUER": "https://id.example.test",
    "TICKETDEPOT_OIDC_CLIENT_ID": "ticketdepot",
    "TICKETDEPOT_OIDC_CLIENT_SECRET": "secret",
    "TICKETDEPOT_PUBLIC_URL": f"https://{HOST}",
}
MAIL_ENV = {
    "TICKETDEPOT_IMAP_HOST": "imap.example.test",
    "TICKETDEPOT_IMAP_USER": "tickets@example.test",
    "TICKETDEPOT_IMAP_PASSWORD": "geheimes-passwort",
    "TICKETDEPOT_MAIL_ADRESSE": "Tickets@Example.test",
}
TOKEN = "test-token"


class FakeImap:
    """So viel von imaplib.IMAP4_SSL, wie postfach.py braucht, mit Antworten in dessen Form."""

    def __init__(self, mails=(), uidvalidity=b"7"):
        self.mails = dict(enumerate(mails, 1))
        self.uidvalidity = uidvalidity
        self.geladen: list[int] = []  # ganze Mails, in der Reihenfolge des Abrufs
        self.groesse: dict[int, int] = {}  # vorgetäuschte RFC822.SIZE
        self.kaputt: set[int] = set()  # Abruf der ganzen Mail: der Server antwortet NO
        self.abbruch: set[int] = set()  # Abruf der ganzen Mail: Verbindung weg
        self.readonly = None
        self.kopf_kaputt: set[int] = set()  # jeder Kopf-Abruf mit dieser UID: NO
        self.befehle: list[tuple] = []  # alle UID-Befehle

    def neu(self, mail):
        self.mails[max(self.mails, default=0) + 1] = mail

    def login(self, user, password):
        return "OK", []

    def select(self, folder, readonly=False):
        self.readonly, self.folder = readonly, folder
        return "OK", [b"1"]

    def response(self, code):
        return code, [self.uidvalidity]

    def uid(self, befehl, *args):
        self.befehle.append((befehl, *args))
        if befehl == "SEARCH":
            return "OK", [" ".join(map(str, sorted(self.mails))).encode()]
        assert befehl == "FETCH"
        uids, teile = [int(u) for u in args[0].split(",")], args[1]
        if "HEADER.FIELDS" in teile:
            if self.kopf_kaputt & set(uids):
                return "NO", [b"cannot fetch"]
            daten = []
            for uid in reversed(uids):  # the server chooses the order of answers and of words
                kopf = re.split(rb"\r?\n\r?\n", self.mails[uid], maxsplit=1)[0] + b"\r\n\r\n"
                groesse = self.groesse.get(uid, len(self.mails[uid]))
                vorne, hinten = (f"UID {uid} ", "") if uid % 2 else ("", f" UID {uid}")
                daten += [(f"9 ({vorne}BODY[HEADER.FIELDS (TO)] {{{len(kopf)}}}".encode(), kopf),
                          f" RFC822.SIZE {groesse}{hinten})".encode()]
            return "OK", daten
        (uid,) = uids
        if uid in self.abbruch:
            raise imaplib.IMAP4.abort("socket error")
        if uid in self.kaputt:
            return "NO", [b"cannot fetch"]
        self.geladen.append(uid)
        return "OK", [(f"9 (UID {uid} BODY[] {{{len(self.mails[uid])}}}".encode(), self.mails[uid]), b")"]

    def logout(self):
        return "BYE", []


def mail(an, *anhaenge, kopf="To", weitergeleitet=None, betreff="Deine Fahrkarte"):
    m = EmailMessage()
    m["From"] = "jemand@example.org"
    m[kopf] = an
    m["Subject"] = betreff
    m.set_content("Anbei das Ticket.")
    for name, daten in anhaenge:
        m.add_attachment(daten, maintype="application", subtype="pdf", filename=name)
    if weitergeleitet is not None:
        m.add_attachment(weitergeleitet)  # message/rfc822
    return bytes(m)


@pytest.fixture
def welt(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    z = zugang(tmp_path, ENV)
    nutzer = Nutzer(tmp_path / "basis")
    einst = postfach.aus_env(MAIL_ENV)
    app = create_app(None, token=TOKEN, port=8790, hosts=(HOST,), zugang=z, nutzer=nutzer,
                     mail_adresse=einst.adresse)
    imap = FakeImap()
    abholer = postfach.Postfach(einst, nutzer, verbinde=lambda _: imap)
    with TestClient(app, base_url=f"https://{HOST}") as client:
        yield types.SimpleNamespace(
            client=client, z=z, nutzer=nutzer, basis=tmp_path / "basis", imap=imap, abholer=abholer,
            a=anmelden(z, "anna"), b=anmelden(z, "ben"))


def anmelden(z, sub):
    user = z.store.add_user(sub, None, ("user",), external_id=sub)
    now = time.time()
    return types.SimpleNamespace(id=user,
                                 cookie=z.store.create_session(user, ["app-ticketdepot-user"], now + 3600, now))


def get(welt, person, path):
    return welt.client.get(path, headers={"Cookie": f"ticketdepot_zugang={person.cookie}"},
                           follow_redirects=False)


def post(welt, person, path, **kwargs):
    return welt.client.post(path, headers={"Cookie": f"ticketdepot_zugang={person.cookie}",
                                           "X-Ticketdepot-Token": TOKEN, "Origin": f"https://{HOST}"},
                            follow_redirects=False, **kwargs)


def adresse(welt, person) -> str:
    assert post(welt, person, "/zusenden/adresse/erneuern").status_code == 303
    return re.search(r'value="(tickets\+[^"]+)"', get(welt, person, "/zusenden").text)[1]


def schluessel(welt, person) -> str:
    antwort = post(welt, person, "/zusenden/schluessel/erneuern")
    assert antwort.status_code == 200
    return re.search(r'id="schluessel"[^>]*value="([^"]+)"', antwort.text)[1]


def auftraege(welt, person) -> set[str]:
    return {j["order_number"] for j in welt.nutzer.fuer(person.id).api.overview()["journeys"]}


def senden(welt, key, *dateien, **headers):
    files = [("pdf", (name, daten, "application/pdf")) for name, daten in dateien]
    kopf = {"Authorization": f"Bearer {key}", **headers} if key is not None else headers
    return welt.client.post("/eingang", headers=kopf, files=files or None, follow_redirects=False)


# ----------------------------------------------------------------- Mail


def test_the_address_has_a_lowercase_secret_of_128_bits(welt):
    assert re.fullmatch(r"tickets\+[a-z0-9]{32}@example\.test", adresse(welt, welt.a))


@pytest.mark.parametrize("kopf", ["To", "Cc", "Delivered-To", "X-Original-To"])
def test_a_mail_is_matched_by_its_plus_address(welt, kopf):
    welt.imap.neu(mail(adresse(welt, welt.a), ("t.pdf", PDF_1), kopf=kopf))
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == {"900000000101"}
    assert auftraege(welt, welt.b) == set()
    assert welt.imap.readonly is True


def test_upper_case_and_a_display_name_still_match(welt):
    welt.imap.neu(mail(f"Tickets <{adresse(welt, welt.a).upper()}>", ("t.pdf", PDF_1)))
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == {"900000000101"}


def test_unknown_recipients_are_ignored_and_not_downloaded(welt):
    an = adresse(welt, welt.a)
    geheim = an.split("+")[1].split("@")[0]
    for falsch in ("tickets@example.test", "tickets+0000@example.test", f"tickets+{geheim}@evil.test",
                   f"other+{geheim}@example.test"):
        welt.imap.neu(mail(falsch, ("t.pdf", PDF_1)))
    welt.abholer.runde()
    assert welt.imap.geladen == []
    assert auftraege(welt, welt.a) == set()


def test_a_forwarded_mail_inside_a_mail(welt):
    innen = EmailMessage()
    innen["Subject"] = "Buchung"
    innen.set_content("Text")
    innen.add_attachment(PDF_1, maintype="application", subtype="pdf", filename="t.pdf")
    welt.imap.neu(mail(adresse(welt, welt.a), weitergeleitet=innen))
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == {"900000000101"}


def test_two_people_are_never_mixed(welt):
    an_a, an_b = adresse(welt, welt.a), adresse(welt, welt.b)
    welt.imap.neu(mail(an_a, ("t.pdf", PDF_1)))
    welt.imap.neu(mail(an_b, ("t.pdf", PDF_2)))
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == {"900000000101"}
    assert auftraege(welt, welt.b) == {"900000000202"}


def test_each_mail_is_processed_once_also_after_a_restart(welt):
    welt.imap.neu(mail(adresse(welt, welt.a), ("t.pdf", PDF_1)))
    welt.abholer.runde()
    welt.abholer.runde()
    postfach.Postfach(welt.abholer.einst, welt.nutzer, verbinde=lambda _: welt.imap).runde()
    assert welt.imap.geladen == [1]
    welt.imap.uidvalidity = b"8"  # the mailbox was rebuilt: the numbers mean other mails now
    welt.abholer.runde()
    assert welt.imap.geladen == [1, 1]


def test_too_big_is_not_downloaded(welt):
    welt.imap.neu(mail(adresse(welt, welt.a), ("t.pdf", PDF_1)))
    welt.imap.groesse[1] = postfach.MAIL_LIMIT + 1
    welt.abholer.runde()
    assert welt.imap.geladen == [] and auftraege(welt, welt.a) == set()
    assert "1 Mail zu groß" in get(welt, welt.a, "/zusenden").text


def test_a_pdf_over_the_limit_and_too_many_attachments(welt, monkeypatch):
    an = adresse(welt, welt.a)
    monkeypatch.setattr(eingang, "SHARE_LIMIT", len(PDF_1) - 1)
    welt.imap.neu(mail(an, ("t.pdf", PDF_1)))
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == set()
    monkeypatch.setattr(eingang, "SHARE_LIMIT", 40 * 1024 * 1024)
    monkeypatch.setattr(eingang, "MAX_ANHAENGE", 1)
    welt.imap.neu(mail(an, ("a.pdf", PDF_1), ("b.pdf", PDF_2)))
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == {"900000000101"}


def test_a_file_that_only_calls_itself_pdf(welt):
    text = b"Auftragsnummer: 900000000999\n<script>alert(1)</script>"
    welt.imap.neu(mail(adresse(welt, welt.a), ("../../<b>x</b>.pdf", text),
                       betreff="<script>betreff</script>"))
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == set()
    seite = get(welt, welt.a, "/zusenden").text
    assert "1 PDF nicht gelesen" in seite
    assert "<b>x</b>" not in seite and "betreff</script>" not in seite
    assert not list((welt.basis / "nutzer" / welt.a.id / "pdfs").iterdir())


@pytest.mark.parametrize("stoerung", ["kaputt", "leer", "ausnahme"])
def test_a_broken_mail_does_not_block_the_next(welt, stoerung, monkeypatch, caplog):
    an = adresse(welt, welt.a)
    if stoerung == "ausnahme":
        echt = Api.import_bytes

        def bricht(self, name, data):
            if data == PDF_2:
                raise KeyError("geheimer Inhalt")
            return echt(self, name, data)

        monkeypatch.setattr(Api, "import_bytes", bricht)
    welt.imap.neu(b"\xff\x00 kein MIME" if stoerung == "leer" else mail(an, ("x.pdf", PDF_2)))
    welt.imap.neu(mail(an, ("t.pdf", PDF_1)))
    if stoerung == "kaputt":
        welt.imap.kaputt.add(1)
    with caplog.at_level(logging.WARNING):
        welt.abholer.runde()
    assert "900000000101" in auftraege(welt, welt.a)
    assert "geheimer Inhalt" not in caplog.text and an not in caplog.text


def test_a_lost_connection_or_full_disk_is_tried_again(welt, monkeypatch):
    an = adresse(welt, welt.a)
    welt.imap.neu(mail(an, ("t.pdf", PDF_1)))
    welt.imap.abbruch.add(1)
    with pytest.raises(imaplib.IMAP4.abort):
        welt.abholer.runde()
    welt.imap.abbruch.clear()
    echt = Api.import_bytes
    monkeypatch.setattr(Api, "import_bytes", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == set()
    monkeypatch.setattr(Api, "import_bytes", echt)
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == {"900000000101"}


def test_the_page_shows_the_last_mail_import(welt):
    an = adresse(welt, welt.a)
    assert "Noch keine Mail" in get(welt, welt.a, "/zusenden").text
    welt.imap.neu(mail(an, ("t.pdf", PDF_1)))
    welt.abholer.runde()
    assert re.search(r"Zuletzt \d\d\.\d\d\., 1 Ticket neu", get(welt, welt.a, "/zusenden").text)
    welt.imap.neu(mail(an, ("t.pdf", PDF_1)))
    welt.abholer.runde()
    assert "1 Ticket schon bekannt" in get(welt, welt.a, "/zusenden").text
    assert "Zuletzt" not in get(welt, welt.b, "/zusenden").text


def test_renew_and_switch_off(welt):
    alt = adresse(welt, welt.a)
    neu = adresse(welt, welt.a)
    assert alt != neu
    welt.imap.neu(mail(alt, ("t.pdf", PDF_1)))
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == set()
    assert post(welt, welt.a, "/zusenden/adresse/beenden").status_code == 303
    welt.imap.neu(mail(neu, ("t.pdf", PDF_1)))
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == set()
    assert "tickets+" not in get(welt, welt.a, "/zusenden").text


def test_one_line_in_the_log_without_secrets_when_the_network_fails(welt, caplog):
    def kein_netz(_):
        raise OSError("geheimes-passwort imap.example.test")

    abholer = postfach.Postfach(welt.abholer.einst, welt.nutzer, verbinde=kein_netz)
    with caplog.at_level(logging.WARNING):
        abholer.runde_sicher()
    assert [r.getMessage() for r in caplog.records] == ["Postfach nicht abgerufen (OSError)."]


def test_tls_with_a_checked_certificate(monkeypatch):
    gesehen = {}
    monkeypatch.setattr(imaplib, "IMAP4_SSL",
                        lambda host, port, **kw: gesehen.update(kw, host=host, port=port))
    postfach.verbinden(postfach.aus_env(MAIL_ENV))
    ctx = gesehen["ssl_context"]
    assert (gesehen["host"], gesehen["port"]) == ("imap.example.test", 993)
    assert ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED and gesehen["timeout"]


def test_a_big_mailbox_costs_few_calls(welt, monkeypatch):
    an = adresse(welt, welt.a)
    fremd = mail("jemand@example.test")
    for _ in range(5000):
        welt.imap.neu(fremd)
    welt.imap.mails[1234] = mail(an, ("t.pdf", PDF_1))
    welt.imap.mails[4321] = mail(an, ("t.pdf", PDF_2))
    geschrieben = []
    echt = eingang.schreiben
    monkeypatch.setattr(eingang, "schreiben", lambda o, datei, inhalt: (
        geschrieben.append(datei), echt(o, datei, inhalt)))
    welt.abholer.runde()
    befehle = [b[0] for b in welt.imap.befehle]
    assert (befehle.count("SEARCH"), befehle.count("FETCH")) == (1, 25 + 2)
    assert geschrieben.count("postfach.json") == 25 + 2
    assert welt.imap.geladen == [1234, 4321]
    assert auftraege(welt, welt.a) == {"900000000101", "900000000202"}
    welt.imap.befehle.clear()
    geschrieben.clear()
    welt.abholer.runde()
    assert [b[0] for b in welt.imap.befehle] == ["SEARCH"] and geschrieben == []


def test_an_import_is_remembered_at_once(welt, monkeypatch):
    an = adresse(welt, welt.a)
    welt.imap.neu(mail(an, ("t.pdf", PDF_1)))
    welt.imap.neu(mail(an, ("t.pdf", PDF_2)))
    welt.imap.abbruch.add(2)  # gone in the middle of the batch
    with pytest.raises(imaplib.IMAP4.abort):
        welt.abholer.runde()
    welt.imap.abbruch.clear()
    welt.abholer.runde()
    assert welt.imap.geladen == [1, 2]


def test_only_the_last_30_days_are_searched(welt, monkeypatch):
    monkeypatch.setattr(api_module, "_now", lambda: datetime(2027, 1, 14, 0, 30))
    welt.abholer.runde()
    assert welt.imap.befehle == [("SEARCH", None, "SINCE", "15-Dec-2026")]


def test_a_mail_whose_header_cannot_be_fetched_does_not_block_its_batch(welt):
    an = adresse(welt, welt.a)
    welt.imap.neu(mail(an, ("t.pdf", PDF_2)))
    welt.imap.neu(mail(an, ("t.pdf", PDF_1)))
    welt.imap.kopf_kaputt.add(1)
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == {"900000000101"}
    welt.imap.kopf_kaputt.clear()
    welt.abholer.runde()
    assert auftraege(welt, welt.a) == {"900000000101", "900000000202"}


# ----------------------------------------------------------------- Einstellungen


def test_defaults_and_off(caplog):
    einst = postfach.aus_env(MAIL_ENV)
    assert (einst.port, einst.ordner, einst.minuten, einst.adresse) == (993, "INBOX", 5, "tickets@example.test")
    assert postfach.aus_env({}) is None and not caplog.records
    halb = {k: v for k, v in MAIL_ENV.items() if k != "TICKETDEPOT_IMAP_PASSWORD"}
    with caplog.at_level(logging.WARNING):
        assert postfach.aus_env(halb) is None
    assert "TICKETDEPOT_IMAP_PASSWORD" in caplog.text


@pytest.mark.parametrize("name, wert", [
    ("TICKETDEPOT_IMAP_PORT", "x"), ("TICKETDEPOT_MAIL_MINUTEN", "0"),
    ("TICKETDEPOT_MAIL_ADRESSE", "kein-at"), ("TICKETDEPOT_MAIL_ADRESSE", "a+b@example.test"),
    ("TICKETDEPOT_MAIL_ADRESSE", "a" * 32 + "@example.test"),
])
def test_wrong_settings_stop_the_start(name, wert):
    with pytest.raises(StartRefused, match=name):
        postfach.aus_env({**MAIL_ENV, name: wert})


def test_without_mail_settings_nothing_of_it_is_visible(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    z = zugang(tmp_path, ENV)
    app = create_app(None, token=TOKEN, port=8790, hosts=(HOST,), zugang=z, nutzer=Nutzer(tmp_path / "b"))
    with TestClient(app, base_url=f"https://{HOST}") as client:
        welt = types.SimpleNamespace(client=client)
        anna = anmelden(z, "anna")
        seite = get(welt, anna, "/zusenden").text
        assert "Per Mail" not in seite and "/zusenden/adresse" not in seite
        assert "iPhone" in seite
        assert post(welt, anna, "/zusenden/adresse/erneuern").status_code in (404, 405)


@pytest.mark.parametrize("mit_mail", [True, False])
def test_the_server_fetches_only_with_the_settings(tmp_path, monkeypatch, mit_mail):
    from ticketdepot.web.laufzeit import Laufzeit

    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    for key, value in (ENV | (MAIL_ENV if mit_mail else {})).items():
        monkeypatch.setenv(key, value)
    srv = Laufzeit(None, 0)
    srv.server_close()
    assert (srv.postfach is not None) == mit_mail


def test_the_desktop_app_has_none_of_it(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    for key, value in MAIL_ENV.items():
        monkeypatch.setenv(key, value)
    app = create_app(Api(), token=TOKEN, port=8775)
    with TestClient(app, base_url="http://127.0.0.1:8775") as client:
        kopf = {"Authorization": "Bearer x"}
        assert client.post("/eingang", headers=kopf).status_code == 403  # no token: refused as before
        assert client.post("/eingang", headers={**kopf, "X-Ticketdepot-Token": TOKEN}).status_code == 404
        assert client.get("/zusenden").status_code == 404
        assert "/zusenden" not in client.get("/").text + client.get("/import").text


# ----------------------------------------------------------------- POST /eingang


def test_the_shortcut_uploads_with_the_key(welt):
    key = schluessel(welt, welt.a)
    antwort = senden(welt, key, ("t.pdf", PDF_1))
    assert (antwort.status_code, antwort.text) == (200, "1 Ticket neu.")
    assert antwort.headers["content-type"].startswith("text/plain")
    assert senden(welt, key, ("t.pdf", PDF_1)).text == "1 Ticket schon bekannt."
    assert senden(welt, key, ("t.pdf", PDF_2), ("x.pdf", b"nein")).text == "1 Ticket neu, 1 PDF nicht gelesen."
    assert auftraege(welt, welt.a) == {"900000000101", "900000000202"}
    assert auftraege(welt, welt.b) == set()


def test_only_the_hash_is_stored_and_the_key_is_shown_once(welt):
    key = schluessel(welt, welt.a)
    ordner = welt.basis / "nutzer" / welt.a.id
    assert all(key.encode() not in p.read_bytes() for p in ordner.rglob("*") if p.is_file())
    assert key not in get(welt, welt.a, "/zusenden").text


def test_wrong_missing_renewed_or_revoked_keys_get_401_without_detail(welt):
    alt = schluessel(welt, welt.a)
    neu = schluessel(welt, welt.a)
    an = adresse(welt, welt.a).split("+")[1].split("@")[0]
    for key in (alt, "falsch", "", None, an):
        antwort = senden(welt, key, ("t.pdf", PDF_1))
        assert (antwort.status_code, antwort.text) == (401, "Unauthorized"), key
    assert post(welt, welt.a, "/zusenden/schluessel/beenden").status_code == 303
    assert senden(welt, neu, ("t.pdf", PDF_1)).status_code == 401
    assert auftraege(welt, welt.a) == set()


def test_eingang_has_the_size_limit_and_wants_a_form(welt, monkeypatch):
    key = schluessel(welt, welt.a)
    kopf = {"Authorization": f"Bearer {key}"}
    assert welt.client.post("/eingang", headers=kopf, content=b"x").status_code == 415
    assert welt.client.post("/eingang", headers=kopf, content=iter([b"x"])).status_code == 411
    assert senden(welt, key).status_code == 415
    monkeypatch.setattr(eingang, "SHARE_LIMIT", 100)
    assert senden(welt, key, ("t.pdf", PDF_1)).status_code == 413
    assert auftraege(welt, welt.a) == set()


def test_the_protection_of_the_other_routes_stays(welt):
    key = schluessel(welt, welt.a)
    assert senden(welt, key, ("t.pdf", PDF_1), Origin="https://evil.example").status_code == 403
    assert senden(welt, key, ("t.pdf", PDF_1), Host="evil.example").status_code == 403
    kopf = {"Authorization": f"Bearer {key}"}
    for pfad in ("/import", "/teilen", "/zusenden/schluessel/erneuern", "/eingang/"):
        antwort = welt.client.post(pfad, headers=kopf, follow_redirects=False)
        assert antwort.status_code in (401, 403), pfad
    assert welt.client.get("/eingang", follow_redirects=False).status_code == 303
    assert welt.client.get("/zusenden", follow_redirects=False).status_code == 303
