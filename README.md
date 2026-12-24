# Ticketdepot

Lokale App (Windows + macOS) für eigene DB-Tickets: Sie liest Ticket-PDFs ein, holt für genau diese Züge die tatsächliche Ankunft und sagt pro Fahrt, was dir zusteht – mit einer Frage, den Euro-Beträgen je Antwort, einer Frist und einer Aktion.

Kein Server im Netz, kein Konto, keine Kosten. Die App läuft auf deinem Rechner (`127.0.0.1`), die Oberfläche öffnet sich im Browser, die Daten liegen in einer SQLite-Datei.

## Installieren

Unter [Releases](../../releases) die Datei für dein System laden:

- **Windows:** `Ticketdepot-<version>-windows.exe` starten. Blockiert der Virenscanner die .exe, die `.zip` entpacken und `Ticketdepot.exe` darin starten.
- **macOS (Apple Silicon):** `Ticketdepot-<version>-macos-arm64.dmg` öffnen, Ticketdepot nach „Programme“ ziehen.

Die App ist nicht signiert, deshalb warnt das System beim ersten Start:

- **Windows:** „Der Computer wurde durch Windows geschützt“ → **Weitere Informationen** → **Trotzdem ausführen**.
- **macOS:** Start wird blockiert → **Systemeinstellungen → Datenschutz & Sicherheit** → unten **Trotzdem öffnen**.

Beenden über das Kontomenü oben rechts (**Beenden**) oder das Symbol in der Taskleiste bzw. Menüleiste. Die App hat kein Dock-Symbol – vor dem Löschen oder Aktualisieren so beenden. Ein zweiter Start öffnet nur den Browser zur laufenden App. Die Seite ist zuerst dunkel; der Knopf oben rechts schaltet auf hell, im Kontomenü gibt es dazu „System“ (folgt dem Gerät). Daten: `%APPDATA%\Ticketdepot` bzw. `~/Library/Application Support/Ticketdepot` – sie bleiben bei Updates erhalten.

## Tickets hinzufügen

**Tickets hinzufügen** oben auf „Offen“ nimmt mehrere PDFs auf einmal. Am Computer lassen
sie sich auch auf die Seite ziehen, und **Aus Downloads importieren** liest alle
Ticket-PDFs von bahn.de aus dem Ordner Downloads. Ein schon bekanntes Ticket wird
aktualisiert, nicht doppelt angelegt. Danach holt die App die Verspätungen im
Hintergrund, eine Fahrt nach der anderen; eine Zeile oben zeigt, wie weit sie ist.

## Auf dem Telefon

Die Desktop-App antwortet nur unter `127.0.0.1` und `localhost` (Host-Prüfung in
`ticketdepot/web/sicherheit.py`) und hat keine Anmeldung. Vom Telefon aus geht
Ticketdepot nur über einen Heimserver mit Anmeldung (unten), erreichbar unter einer
HTTPS-Adresse.

Dort lässt es sich wie eine App auf den Startbildschirm legen: iPhone: Safari › Teilen ›
**Zum Home-Bildschirm**; Android: Chrome › **App installieren**. Ticketdepot öffnet dann
ohne Browserleiste, mit eigenem Symbol.

- **Android:** In der installierten App steht Ticketdepot im **Teilen**-Menü für PDFs,
  etwa aus der Mail oder dem DB Navigator. Ist die Anmeldung abgelaufen, erst anmelden
  und dann noch einmal teilen.
- **iPhone:** Safari kann eine Web-App nicht ins Teilen-Menü eintragen. Dort
  **Tickets hinzufügen** öffnen und das PDF aus der Dateien-App wählen – oder auf dem
  Heimserver den [Kurzbefehl](docs/iphone-kurzbefehl.md) einrichten.

**Heimserver mit Pocket ID:** Ticketdepot meldet selbst an
(`ticketdepot/web/anmeldung.py`, mit zugang): Mit `TICKETDEPOT_LOGIN=pocket-id` und den
Einstellungen des Clients kommt nur hinein, wer in `app-ticketdepot-user` ist. Ohne
Anmeldung sind nur `/healthz`, `/api/ping`, das Manifest, der Service Worker, die
Offline-Seite, die Symbole, das Kalenderabo (mit seinem Geheimnis), `POST /eingang`
(mit dem Schlüssel der Person) und `GET /launchpad/zeile` erreichbar. Die Namen der Adresse erlaubt
`TICKETDEPOT_HOSTS`. „Beenden“ und „Aus Downloads“ gibt es dort nicht; abmelden geht im
Kontomenü.

**Zeile auf dem Launchpad:** Mit `LAUNCHPAD_KEY` (mindestens 32 Zeichen, derselbe wie beim
Launchpad) liefert `GET /launchpad/zeile` die Zeile von „Offen“ für eine Person. Ohne den
Schlüssel gibt es die Adresse nicht.

**Daten je Person:** Jede angemeldete Person sieht nur ihre eigenen Tickets; sie liegen unter
`nutzer/<id>/` im Datenordner. Wer den Server betreibt, kann alle Ordner lesen. Tickets
werden auf der Seite hochgeladen, `--import` gibt es dort nicht. Bestehende Daten ohne
Person übernimmt `tools/nutzer_uebernehmen.py`.

**Mitteilungen:** Unter **Mitteilungen** im Kontomenü je Gerät einschalten. Sie kommen, wenn
ein Anspruch bereitliegt oder eine Fahrt wissen will, ob du gefahren bist, jedes davon
einmal. Geprüft wird täglich um 09:00 Uhr (Europe/Berlin), mit `TICKETDEPOT_PUSH_ZEIT=HH:MM`
zu einer anderen Zeit. `TICKETDEPOT_PUSH_KONTAKT` setzt die Kontaktadresse für den
Push-Dienst; ohne sie ist es die Adresse der App.

**Kalender abonnieren:** Ebenfalls im Kontomenü. Die offenen Fristen erscheinen als Termine
in iPhone, Mac oder Google Kalender. Die Adresse ist geheim, funktioniert aber ohne
Anmeldung: Wer sie kennt, sieht Strecke, Zug und Fristen. Sie lässt sich ersetzen oder
abschalten.

**Vom iPhone teilen:** Unter **Tickets zusenden** im Kontomenü einen Schlüssel erzeugen. Ein
[Kurzbefehl](docs/iphone-kurzbefehl.md) schickt PDFs damit an `POST /eingang`
(`Authorization: Bearer <schlüssel>`, Formularfeld `pdf`). Gespeichert wird nur der Hash.

**Tickets per Mail** (nur Heimserver, aus, solange nichts gesetzt ist): Ticketdepot liest ein
Postfach per IMAP über TLS. Jede Person schaltet unter **Tickets zusenden** ihre eigene Adresse
`name+<geheimnis>@domain` ein und leitet Ticket-Mails dorthin weiter. Der Anbieter muss
Plus-Adressen zustellen.

| Variable | Bedeutung | Standard |
|---|---|---|
| `TICKETDEPOT_IMAP_HOST` | IMAP-Server | – |
| `TICKETDEPOT_IMAP_PORT` | Port für IMAP mit TLS | `993` |
| `TICKETDEPOT_IMAP_USER` | Anmeldename | – |
| `TICKETDEPOT_IMAP_PASSWORD` | Passwort, am besten ein App-Passwort | – |
| `TICKETDEPOT_MAIL_ADRESSE` | Adresse des Postfachs, `name@domain` ohne `+`, Name höchstens 31 Zeichen | – |
| `TICKETDEPOT_IMAP_ORDNER` | Ordner (nur ASCII) | `INBOX` |
| `TICKETDEPOT_MAIL_MINUTEN` | Abstand zwischen zwei Abrufen | `5` |

Ohne Host, Anmeldename, Passwort und Adresse gibt es die Mail-Funktion nicht. Gesucht wird nur
in den Mails der letzten 30 Tage. Gelesen werden
nur PDF-Anhänge (auch aus einer als Anhang weitergeleiteten Mail) aus Mails bis 40 MB. Die
Mails bleiben ungeändert im Postfach; welche erledigt sind, steht in `postfach.json` im
Datenordner.

**Nimm ein eigenes Postfach nur dafür, nicht deinen normalen Posteingang:** Mit dem Passwort
in den Einstellungen lässt sich das ganze Postfach lesen. Ticketdepot fasst nur Mails an die
persönlichen Adressen an, aber wer an die Einstellungen kommt, kann alles lesen.

`POST /teilen` braucht kein Token der Seite, nimmt aber nur Formulare ohne `Origin` oder
von der eigenen Adresse an; eine fremde Webseite wird abgelehnt, ebenso jeder fremde
Hostname. Auf dem Heimserver braucht es außerdem die Anmeldung.

## Was die App pro Fahrt entscheidet

| Verspätung am Ziel | Ja, gefahren | Nein, nicht gefahren |
|---|---|---|
| < 20 min | Kein Handlungsbedarf (keine Frage) | |
| 20–59 min | Kein Anspruch | Später fahren (Zugbindung aufgehoben), bis 1 Jahr nach Reisedatum |
| 60–119 min | 25 % Entschädigung | Geld zurück **oder** später fahren |
| ≥ 120 min | 50 % Entschädigung | Geld zurück **oder** später fahren |
| Zugausfall, Teilausfall, Haltausfall, Anschluss verpasst | hängt von deiner Ankunft ab („Wann bist du angekommen?“) | später fahren; Geld zurück nur, wenn du dadurch ≥ 60 min später angekommen wärst |
| Abfahrt zu früh (Fahrplanänderung) | nach Verspätung am Ziel | später fahren |

- **Ausfälle** werden unterschieden: ganzer Abschnitt ausgefallen (Zugausfall), vorzeitig geendet oder später begonnen (Teilausfall), nur dein Halt entfiel (Haltausfall). So steht es auch im Nachweis-PDF.
- **Anschluss verpasst** erkennt die App aus den Daten. Zeigen die Daten den Umstieg als geschafft, du hast ihn aber trotzdem verpasst: „Anschluss verpasst?“ auf der Karte (nur bei Umstieg auf demselben Ticket). Fehlt ein Zug ganz in den Daten (vorab gestrichen): „Zug fiel aus“.
- **Zugbindung war aufgehoben, Zug hat später aufgeholt:** Maßgeblich ist die Prognose (ab 20 min am Ziel), nicht die spätere Ankunft. Bist du deshalb nicht gefahren, schiebt „Zugbindung war aufgehoben? In den Vorrat“ das Ticket trotzdem in den Vorrat. Im Nachweis-PDF steht das als eigene Angabe – den Screenshot der DB-Meldung am besten per „Nachweis-Bild hinzufügen“ dazulegen.
- Hin- und Rückfahrt zu einem Preis: Basis ist der halbe Preis. Entschädigungen unter 4 € zahlt die DB nicht aus.
- Fristen zählen ab Reisedatum (Abfahrt). Die App setzt für Anträge **3 Monate** (bahn.de nennt 12 Monate); Vorrat-Tickets gelten 1 Jahr.
- „Bald fällig“: Anträge 21 Tage vor der Frist, Vorrat-Tickets 30 Tage vor Ablauf. Am selben Tag liegt der Kalendereintrag. Ist die eigene Frist verpasst, zeigt die App die Frist laut bahn.de.
- Grundlage ist die *erwartete* Verspätung; die App sieht die *tatsächliche* als Näherung. Waren ab 60 min angekündigt und der Zug hat aufgeholt, bietet sie keine Erstattung an; die Vorrats-Karte erinnert dann daran, dass du bei der DB Geld zurück verlangen kannst.
- Alle Regeln, Schwellen, Texte und die offiziellen bahn.de-Seiten stehen in [`ticketdepot/rules.py`](ticketdepot/rules.py) (`LAST_VERIFIED`). `python tools/check_links.py` prüft die Links.

**Vorrat:** Für ein Ticket, das du später nutzen willst, gibt es ein **Nachweis-PDF**: das Original-Ticket unverändert (Barcode bleibt gültig) plus eine Seite mit Verspätung, Gültigkeit und Quelle. Aufs Handy legen (Dateien/Drive) und bei der Kontrolle zeigen. Mit **Nachweis-Bild hinzufügen** kommt ein eigener Beleg dazu, z. B. der Screenshot der DB-Meldung „Zugbindung aufgehoben“: als eigene Seite am Ende des PDFs. Dazu **In Kalender** (.ics oder Google Kalender).

## Woher die Verspätungen kommen

Aus dem öffentlichen Datensatz [piebro/deutsche-bahn-data](https://huggingface.co/datasets/piebro/deutsche-bahn-data) (DB-IRIS-Echtzeitdaten, CC BY 4.0). Der Ansatz folgt der Open-Source-App [delay_bahn](https://github.com/sha2nkt/delay_bahn). Abgefragt werden nur die Züge deiner Tickets, per HTTP-Range-Request direkt aus den Parquet-Dateien; das Ergebnis wird lokal gespeichert.

- **Abgeschlossene Monate:** Monatsdatei, ca. 5–20 s pro Fahrt, endgültig.
- **Laufender Monat:** rohe IRIS-Antworten des Reisetags, 30–60 s pro Fahrt, nach 2 Tagen endgültig.
- Hat sich der Fahrplan nach der Buchung verschoben (bis 60 min), findet die App den Zug trotzdem; gemessen wird gegen die Zeiten auf dem Ticket.
- Grenzen: nur Bahnhöfe in Deutschland; U-Bahn, Tram und Bus sind nicht erfasst.

## Entwickeln

Python 3.11+:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock -r requirements.txt   # Windows: .venv\Scripts\pip ...
.venv/bin/pip install --no-deps vendor/*.whl     # Windows: die drei Dateien einzeln angeben
.venv/bin/python -m ticketdepot                  # oder Doppelklick auf Ticketdepot.command / Ticketdepot.bat
```

Optionen: `--port`, `--no-open`, `--no-tray`, `--data <ordner>`, `--import <ordner>`. `Ticketdepot-Test.command` startet mit den Testtickets aus `testdaten/` in einer eigenen Datenbank auf Port 8776.

Tests: `.venv/bin/python -m pytest`. Echte Tickets für Parser-Tests gehören nach `tests/fixtures/private/` (von git ignoriert).

| Datei | Zweck |
|---|---|
| `ticketdepot/rules.py` | Fahrgastrechte → `Verdict` (eine Frage, Beträge, Frist, Aktion); alle Regeln und Quellen |
| `ticketdepot/ticket_pdf.py` | DB-Ticket-PDF → `Ticket` |
| `ticketdepot/delays.py` | tatsächliche Zeiten pro Teilstrecke (Monatsdatei oder Roh-IRIS) |
| `ticketdepot/proof_pdf.py` | Nachweis-PDF: Original-Ticket + angehängte Nachweisseite (inkrementelles Update) |
| `ticketdepot/calendar_ics.py` | Kalendereinträge (.ics, Google-Kalender-Link) |
| `ticketdepot/store.py` | SQLite im Benutzerordner, mit Schema-Migration |
| `ticketdepot/api.py`, `web/` | API für die Oberfläche (FastAPI, uvicorn); Host-Prüfung und Token pro Start; Desktop nur `127.0.0.1`, Heimserver mit Anmeldung |
| `ticketdepot/__main__.py` | Start: Server, Browser, Tray-Symbol, nur eine Instanz |
| `ticketdepot/web/templates/`, `web/statisch/` | Oberfläche: Seiten in der Shell von gefuehl (Jinja, HTMX), eigenes CSS nur für Layout |

## Release

`__version__` in `ticketdepot/__init__.py` erhöhen, dann Tag pushen:

```bash
git tag v0.1.0 && git push origin v0.1.0
```

Die GitHub Action [`release.yml`](.github/workflows/release.yml) testet, baut auf Windows und macOS (PyInstaller, `packaging/ticketdepot.spec`), startet die gebaute App einmal zur Probe und legt ein Release mit `.exe`, `.zip` und `.dmg` an. Ohne Release (nur zum Testen der Builds): in GitHub unter **Actions → release → Run workflow**; die Dateien liegen dann als Artefakte am Lauf. Die Windows-.exe entsteht nur dort, weil PyInstaller nicht cross-kompiliert. Lokal (für das eigene System): `python tools/prepare_build.py && pyinstaller packaging/ticketdepot.spec`.

## Lizenz

GNU AGPL-3.0 ([LICENSE](LICENSE)), weil PyMuPDF mitgeliefert wird. Weitere Komponenten und Daten: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Kein Angebot der Deutschen Bahn. Verbindlich ist, was die DB entscheidet.
