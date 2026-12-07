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

Beenden über **Beenden** oben rechts auf der Seite oder das Symbol in der Taskleiste bzw. Menüleiste. Die App hat kein Dock-Symbol – vor dem Löschen oder Aktualisieren so beenden. Ein zweiter Start öffnet nur den Browser zur laufenden App. Hell oder dunkel: folgt dem Gerät; der Knopf ◐ / ☀ / ☾ oben rechts legt es fest. Daten: `%APPDATA%\Ticketdepot` bzw. `~/Library/Application Support/Ticketdepot` – sie bleiben bei Updates erhalten.

## Auf dem Telefon

Läuft Ticketdepot auf einem Rechner, den das Telefon erreicht (zum Beispiel ein
Heimserver über Tailscale), lässt es sich wie eine App auf den Startbildschirm legen:
iPhone: Safari › Teilen › **Zum Home-Bildschirm**; Android: Chrome › **App installieren**.

**Tickets teilen statt hochladen:**

- **Android:** In der installierten App steht Ticketdepot im **Teilen**-Menü für PDFs,
  etwa aus der Mail oder dem DB Navigator. Dafür braucht die Adresse HTTPS.
- **iPhone:** Safari kann eine Web-App nicht ins Teilen-Menü eintragen, ein Kurzbefehl
  schon. Einmal einrichten:
  1. App **Kurzbefehle** › **+**, oben **An Ticketdepot** nennen.
  2. **(i)** › **Im Share-Sheet anzeigen** einschalten; bei „Empfange … aus dem
     Share-Sheet“ nur **PDFs** anhaken.
  3. Aktion **Wiederholen mit jedem Objekt** (in **Kurzbefehleingabe**).
  4. In die Wiederholung **Inhalte von URL abrufen**:
     URL `http://SERVER:8790/teilen` (`SERVER` = Name des Rechners),
     **Mehr anzeigen** › **Methode** **POST**, **Hauptteil anfordern** **Formular**,
     **Neues Feld hinzufügen** › **Datei**, Schlüssel `pdf`, Wert **Wiederholungsobjekt**.
  5. Nach **Wiederholung beenden**: **Ergebnis anzeigen** mit **Wiederholungsergebnisse**.

  Danach: im PDF **Teilen › An Ticketdepot**. Die Antwort lautet zum Beispiel
  „Auftrag … (Hamburg → Berlin) importiert.“; ein schon bekanntes Ticket wird
  „aktualisiert“, nicht doppelt angelegt.

`POST /teilen` braucht kein Token der Seite: Ein Kurzbefehl kennt es nicht, schickt aber
auch keinen `Origin`. Ein Browser nennt bei jedem Formular die Seite, von der es kommt –
eine fremde Webseite wird deshalb abgelehnt, ebenso jeder fremde Hostname.

**Auf dem Heimserver mit Pocket ID** meldet Ticketdepot selbst an
(`ticketdepot/web/anmeldung.py`, mit zugang): Mit `TICKETDEPOT_LOGIN=pocket-id` und den
Einstellungen des Clients kommt nur hinein, wer in `app-ticketdepot-user` ist. Ohne
Anmeldung sind nur `/healthz`, `/api/ping`, das Manifest, der Service Worker, die
Offline-Seite und die Symbole erreichbar. Die Namen der Adresse erlaubt
`TICKETDEPOT_HOSTS`. „Beenden“ und „Aus Downloads“ gibt es dort nicht; viele PDFs auf
einmal: `docker compose exec ticketdepot python -m ticketdepot --import <ordner>`.
Teilen auf Android geht dort weiter, der iPhone-Kurzbefehl nicht: er hat keine
Anmeldung. Auf dem iPhone dann *PDF importieren* in der Seite nehmen.

**Noch nicht vom Telefon aus:** Ticketdepot antwortet nur unter `127.0.0.1` und
`localhost` (Host-Prüfung in `ticketdepot/web/sicherheit.py`), und es hat keine Anmeldung. Bevor
das Telefon es erreicht, muss der Name des Servers dort zugelassen werden und der
Zugang auf die eigenen Geräte beschränkt sein (Tailscale).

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
- Grundlage ist die *erwartete* Verspätung; die App sieht die *tatsächliche* als Näherung.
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
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip install -r requirements.txt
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
| `ticketdepot/api.py`, `web/` | API für die Oberfläche (FastAPI, uvicorn); nur `127.0.0.1`, Host-Prüfung und Token pro Start |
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
