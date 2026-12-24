"""Tickets per Mail: the home server reads one mailbox over IMAP (hosted only, off unless set).

Each person has `name+<geheimnis>@domain` (web/eingang.py). A mail counts for the person whose
secret stands in To, Cc, Delivered-To or X-Original-To; every other mail is left alone and not
even downloaded. The sender counts for nothing. From the mail only the PDF attachments are used,
also those of a mail forwarded as an attachment; subject, text and file names are never shown,
logged or used as a path. Nothing is answered, deleted or marked (the folder is opened read-only).

Once per mail: `<daten>/postfach.json` keeps the UIDs that are done, per folder and UIDVALIDITY.
A UID is written after its import, so a crash imports it again (harmless, the import knows the
ticket). A mail the server or the disk could not deliver stays open for the next round; a mail
that is broken itself is done, and neither holds up the ones after it.
"""

from __future__ import annotations

import email
import imaplib
import json
import logging
import os
import re
import sqlite3
import ssl
import threading
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from email.utils import getaddresses

from .. import api as api_module
from . import eingang
from .nutzer import Nutzer
from .sicherheit import StartRefused

MAIL_LIMIT = eingang.SHARE_LIMIT  # a whole mail; bigger ones are not downloaded
EMPFAENGER = ("To", "Cc", "Delivered-To", "X-Original-To")
STAND = "postfach.json"
NOETIG = ("TICKETDEPOT_IMAP_HOST", "TICKETDEPOT_IMAP_USER", "TICKETDEPOT_IMAP_PASSWORD",
          "TICKETDEPOT_MAIL_ADRESSE")
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Einstellungen:
    host: str
    port: int
    user: str
    password: str = field(repr=False)
    adresse: str  # name@domain, lower case
    ordner: str
    minuten: int


def aus_env(env: Mapping[str, str] | None = None) -> Einstellungen | None:
    """None: mail is off. StartRefused for a setting that cannot work."""
    env = os.environ if env is None else env
    werte = {name: env.get(name, "").strip() for name in NOETIG}
    fehlt = [name for name, wert in werte.items() if not wert]
    if fehlt:
        if len(fehlt) < len(NOETIG):
            log.warning("Tickets per Mail sind aus, es fehlt: %s.", ", ".join(fehlt))
        return None
    host, user, password, adresse = werte.values()
    adresse = adresse.lower()
    if not re.fullmatch(r"[a-z0-9._-]{1,31}@[a-z0-9.-]+", adresse):
        # 31: the part before the @ may have 64 characters, 33 are "+" and the secret
        raise StartRefused("TICKETDEPOT_MAIL_ADRESSE muss name@domain sein, ohne „+“, "
                           "der Name höchstens 31 Zeichen.")
    return Einstellungen(
        host=host, port=_zahl(env, "TICKETDEPOT_IMAP_PORT", 993), user=user, password=password,
        adresse=adresse, ordner=env.get("TICKETDEPOT_IMAP_ORDNER", "").strip() or "INBOX",
        minuten=_zahl(env, "TICKETDEPOT_MAIL_MINUTEN", 5))


def _zahl(env: Mapping[str, str], name: str, sonst: int) -> int:
    text = env.get(name, "").strip()
    if not text:
        return sonst
    if not text.isdecimal() or not 1 <= int(text) <= 65535:
        raise StartRefused(f"{name} muss eine Zahl ab 1 sein.")
    return int(text)


def verbinden(einst: Einstellungen) -> imaplib.IMAP4_SSL:
    """TLS from the first byte, with certificate and host name checked."""
    return imaplib.IMAP4_SSL(einst.host, einst.port, ssl_context=ssl.create_default_context(),
                             timeout=60)


class Postfach:
    def __init__(self, einst: Einstellungen, nutzer: Nutzer,
                 verbinde: Callable[[Einstellungen], imaplib.IMAP4] = verbinden):
        self.einst = einst
        self._nutzer = nutzer
        self._verbinde = verbinde
        self._ende = threading.Event()
        self._thread: threading.Thread | None = None

    def starten(self) -> None:
        self._thread = threading.Thread(target=self._schleife, name="postfach", daemon=True)
        self._thread.start()

    def beenden(self) -> None:
        self._ende.set()
        if self._thread is not None:
            self._thread.join(5)

    def _schleife(self) -> None:
        while not self._ende.is_set():
            self.runde_sicher()
            self._ende.wait(self.einst.minuten * 60)

    def runde_sicher(self) -> None:
        try:
            self.runde()
        except Exception as fehler:  # only the kind: the text may name the server or the account
            log.warning("Postfach nicht abgerufen (%s).", type(fehler).__name__)

    def runde(self) -> None:
        """Reads every mail that is not done yet."""
        imap = self._verbinde(self.einst)
        ergebnisse: defaultdict[str, Counter] = defaultdict(Counter)  # per person
        try:
            imap.login(self.einst.user, self.einst.password)
            ordner = self.einst.ordner.replace("\\", "\\\\").replace('"', '\\"')
            _ok(imap.select(f'"{ordner}"', readonly=True))
            fach = f"{self.einst.ordner}:{imap.response('UIDVALIDITY')[1][0]!r}"
            uids = [int(u) for u in _ok(imap.uid("SEARCH", None, "ALL"))[0].split()]
            stand = self._nutzer.basis / STAND
            fertig = _fertig(stand, fach) & set(uids)
            for uid in uids:
                if uid in fertig or self._ende.is_set():
                    continue
                try:
                    self._mail(imap, uid, ergebnisse)
                except (imaplib.IMAP4.abort, ConnectionError, TimeoutError, ssl.SSLError):
                    raise  # the connection is gone: all the rest waits for the next round
                except (imaplib.IMAP4.error, OSError, sqlite3.Error) as fehler:
                    log.warning("Eine Mail kommt beim nächsten Abruf wieder (%s).",
                                type(fehler).__name__)
                    continue
                except Exception as fehler:  # the mail itself is broken: not again
                    log.warning("Eine Mail war nicht lesbar (%s).", type(fehler).__name__)
                fertig.add(uid)
                eingang.schreiben(self._nutzer.basis, STAND,
                                  json.dumps({"fach": fach, "fertig": sorted(fertig)}))
        finally:
            self._melden(ergebnisse)
            try:
                imap.logout()
            except Exception:  # the connection is already gone
                pass

    def _mail(self, imap: imaplib.IMAP4, uid: int, ergebnisse: defaultdict[str, Counter]) -> None:
        felder = " ".join(name.upper() for name in EMPFAENGER)
        meta, kopf = _abruf(imap, uid, f"(RFC822.SIZE BODY.PEEK[HEADER.FIELDS ({felder})])")
        if kopf is None:
            return  # deleted in the meantime
        wer = self._empfaenger(email.message_from_bytes(kopf))
        if not wer:
            return
        if int(re.search(rb"RFC822\.SIZE (\d+)", meta)[1]) > MAIL_LIMIT:  # before the download
            for person in wer:
                ergebnisse[person]["zu_gross"] += 1
            return
        _, roh = _abruf(imap, uid, "(BODY.PEEK[])")
        if roh is None:
            return
        pdfs = list(_pdfs(email.message_from_bytes(roh)))
        for person in wer:
            eintrag = self._nutzer.fuer(person)
            zahlen = eingang.importiere(eintrag.api, pdfs)
            ergebnisse[person] += zahlen or Counter(ohne=1)
            eingang.pruefen(eintrag, zahlen)

    def _empfaenger(self, kopf: email.message.Message) -> list[str]:
        """The people this mail is addressed to, by the secret in the plus address."""
        name, domain = self.einst.adresse.split("@")
        werte = [str(wert) for feld in EMPFAENGER for wert in kopf.get_all(feld, [])]
        wer = set()
        for _, adresse in getaddresses(werte):
            lokal, _, ziel = adresse.lower().rpartition("@")
            vorne, plus, geheimnis = lokal.partition("+")
            if ziel == domain and vorne == name and plus:
                wer.update(eingang.personen(self._nutzer, eingang.MAIL_DATEI, geheimnis))
        return sorted(wer)

    def _melden(self, ergebnisse: Mapping[str, Counter]) -> None:
        """The line on /zusenden: when the last mail came and what became of it."""
        for person, zahlen in ergebnisse.items():
            text = json.dumps({"datum": f"{api_module._now():%d.%m.}", "text": eingang.satz(zahlen)})
            eingang.schreiben(self._nutzer.fuer(person).api.daten, eingang.STAND_DATEI, text)


def _ok(antwort: tuple):
    typ, daten = antwort
    if typ != "OK":
        raise imaplib.IMAP4.error("not OK")
    return daten


def _abruf(imap: imaplib.IMAP4, uid: int, was: str) -> tuple[bytes, bytes | None]:
    """A FETCH of one mail: (the words around the literal, the literal or None if it is gone)."""
    daten = _ok(imap.uid("FETCH", str(uid), was))
    teile = [t for t in daten if isinstance(t, tuple)]
    if not teile:
        return b"", None
    meta = teile[0][0] + b" ".join(t for t in daten if isinstance(t, bytes))
    return meta, teile[0][1]


def _pdfs(mail: email.message.Message):
    """Every part that calls itself a PDF or is one; walk() also enters forwarded mails."""
    for teil in mail.walk():
        if teil.is_multipart():
            continue
        daten = teil.get_payload(decode=True) or b""
        name = (teil.get_filename() or "").lower()
        if teil.get_content_type() == "application/pdf" or name.endswith(".pdf") or daten.startswith(b"%PDF-"):
            yield daten


def _fertig(stand, fach: str) -> set[int]:
    try:
        wert = json.loads(stand.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return set(wert["fertig"]) if wert.get("fach") == fach else set()
