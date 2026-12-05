# Neubau von Oberfläche und Server auf dem Hausstack

> **Stand:** 05.12.2026, Plan. Nichts davon ist umgesetzt.
> **Grundlage:** ADR 0002 (`~/Projects/homeserver/docs/adr/0002-suite-ui-stack.md`),
> gefuehl 0.6.0 (`design_conventions.yaml`), Impeccable-Critique von ticketdepot (24/40).
> **Entscheidungen:** Rahul hat am 05.12.2026 F1 bis F7 beantwortet, jeweils mit dem
> Vorschlag. Sie stehen in Abschnitt 11 und sind in den Plan eingearbeitet.

## 1. Ziel in einem Absatz

Ticketdepot bekommt denselben Stack wie die anderen Apps: FastAPI, Jinja2, HTMX und die
Shell von gefuehl 0.6.0. Es bleibt eine App für eine Person (Rahul) und läuft in zwei
Modi aus demselben Code. **Standalone** ist der Download für Windows und macOS, ohne
Login, nur auf `127.0.0.1`, mit Tray-Symbol. **Hosted** ist der Heimserver, mit
Pocket ID über zugang direkt in der App. Damit fallen Pforte und `forward_auth` weg.
Regeln, PDF-Parser, Verspätungsabruf, Nachweis-PDF, Kalender und Datenbank
(`rules.py`, `ticket_pdf.py`, `delays.py`, `proof_pdf.py`, `calendar_ics.py`,
`store.py`, `api.py`) bleiben, wie sie sind. Neu gebaut werden nur Server, Seiten und
Start.

**Kein JavaScript-Frontend.** Nach ADR 0002 wird zuerst geprüft, ob `ui/app.js` etwas
kann, was serverseitig gerenderte Seiten nicht können. Das Ergebnis ist nein (Abschnitt
5.4). Übrig bleibt ein kleines Skript zur Verbesserung (Kopieren in die Zwischenablage,
Drag & Drop am Desktop). Es ist kein Frontend und braucht keine Ausnahme.

## 2. Heutiger Stand (gelesen am 05.12.2026, `main` = `d8c9740`)

| Teil | Heute | Im Neubau |
|---|---|---|
| `server.py` | `ThreadingHTTPServer`, `POST /api/<methode>` ruft jede öffentliche Methode von `Api` auf, Host-Prüfung, Token pro Start (`X-Ticketdepot-Token`), Origin-Prüfung, `POST /teilen` ohne Token, Downloads per GET | entfällt; FastAPI-App `ticketdepot/web/` |
| `pforte.py` | eigener Container, zugang 0.2.0, Caddy fragt `/_pruefen` | entfällt; zugang sitzt in der App |
| `ui/` | eine Seite, `app.js` (905 Zeilen) rendert alles im Browser, `style.css` mit eigener Petrol-Palette, Thema in `localStorage`, eigener Service Worker mit Teilen-Parkplatz | entfällt; Jinja-Seiten in der gefuehl-Shell, Service Worker und Manifest von gefuehl |
| `__main__.py` | Port 8775 fest, Port-Datei, zweiter Start öffnet nur den Browser, Tray (pystray) bzw. Menüleiste (`menubar.py`) | bleibt; startet uvicorn statt `Server` |
| `menubar.py` | AppKit-Menüleiste, ruft `server.serve_forever()` und `server.shutdown()` | bleibt unverändert, bekommt einen kleinen Adapter um uvicorn |
| PyInstaller | `packaging/ticketdepot.spec`, `ui/` als Daten | zusätzlich gefuehl (Vorlagen, CSS), HTMX, FastAPI/uvicorn; zugang **nicht** im Desktop-Build |
| `Dockerfile` | `python -m ticketdepot --no-tray`, Pforte auf 8791 | ein Prozess, `TICKETDEPOT_LOGIN=pocket-id`, nur Port 8790 |
| Tests | `test_server.py` (Sicherheit, Teilen), `test_ui.py` (Palette, Manifest, SW), `test_pforte.py` | Sicherheitstests werden auf die neue App übertragen; UI-Tests prüfen die Konventionen; `test_pforte.py` entfällt |

Was in `app.js` steckt und neu gebaut werden muss:

- Kacheln (offener Betrag, offene Fragen, bald fällig)
- Tabs Offen/Vorrat/Beantragt/Anstehend/Alle
- Filter und Suche
- Routensuche im Vorrat
- die Karte je Fahrt mit elf Zuständen (`body()`): Frage ja/nein, Wahl Geld oder Vorrat, Antrag, Vorrat, Nachweis-Bild, eigene Ankunft, „Anschluss verpasst“, „Zug fiel aus“
- Details mit Feldern (Kontrolle, Antrag, Notiz)
- Antragsassistent als Dialog mit Kopierknöpfen
- Verspätungsabruf in einer Schleife im Browser
- Import (Datei, Drag & Drop, „Aus Downloads“, geteilte PDFs)
- Info & Quellen
- Beenden

## 3. Zwei Modi, kein Mehrpersonen-Design

Es gibt genau eine Person. Kein Besitzer je Zeile, keine Rollen außer `user`, keine
Nutzerverwaltung. Eine zweite Person bekäme eine eigene Instanz mit eigenem
Datenordner (wie ADR 0007 bei finos).

Der Modus wird beim Start einmal festgestellt: `TICKETDEPOT_LOGIN=pocket-id` heißt
hosted, sonst standalone. Er steht in `app.state.modus` und als `gf.hosted` in jeder
Vorlage. Es gibt keinen dritten Modus und keinen Einrichtungsbildschirm. zugangs Modi
„none“ und „local“ werden nicht benutzt, damit der Download nicht erst
`/einrichten` zeigt.

| | Standalone (Download) | Hosted (Heimserver) |
|---|---|---|
| Start | `Ticketdepot.app` / `Ticketdepot.exe`, Tray bzw. Menüleiste, Browser öffnet sich | Container `ticketdepot`, `--no-tray --no-open` |
| Adresse | `http://127.0.0.1:8775/` (Ausweichport über die Port-Datei) | `https://ticketdepot.rmhdvn.de` über Caddy |
| Hört auf | nur `127.0.0.1`; jede andere Adresse bricht den Start ab (`check_listen` bleibt) | `0.0.0.0` im Container; der Port wird nicht mehr veröffentlicht, nur Caddy und das Launchpad erreichen ihn im Docker-Netz (F3) |
| Login | keiner | zugang, Pocket ID, Gruppe `app-ticketdepot-user` |
| Wer ist das? | eine feste lokale Identität, ohne zugang | `z.require(request)` |
| Host-Prüfung | `127.0.0.1:<port>`, `localhost:<port>` (gegen DNS-Rebinding) | `ticketdepot.rmhdvn.de`, `ticketdepot:8790` (Manifest fürs Launchpad), `127.0.0.1:8790` (Healthcheck); aus `TICKETDEPOT_HOSTS` |
| CSRF | Token pro Start (wie heute) + Origin-Prüfung | dasselbe, zusätzlich SameSite=Lax am Sitzungscookie |
| Darstellungs-Cookie | `gefuehl`, nur für diese Adresse (`cookie_domain=None`, nicht `secure`) | `gefuehl` auf `.rmhdvn.de` (mit allen Apps geteilt) |
| Launchpad-Knopf | fehlt (`gf.hosted` falsch) | da |
| Beenden | im Kontomenü | **fehlt** |
| Aus Downloads | auf der Import-Seite | **fehlt** |
| Teilen Android | geht nicht: kein HTTPS, keine installierbare App am Desktop | geht (siehe 7) |
| iPhone-Kurzbefehl | gestrichen (F1) | gestrichen (F1); auf dem iPhone „Tickets hinzufügen“ über die Dateien-App |
| zugang | wird nicht importiert, nicht mitgebaut | `zugang.sqlite` im Datenordner |

**Ausblenden, was nur am Desktop Sinn hat:** Die Vorlagen fragen `gf.hosted`. Die
Routen `POST /beenden` und `POST /import/downloads` gibt es hosted gar nicht erst: Sie
werden nur im Standalone-Modus registriert. Ein Test prüft beides, den fehlenden Knopf
und das 404.

### 3.1 Zugang direkt in der App (hosted)

```python
z = Zugang(app="ticketdepot", roles=("user",), store=daten / "zugang.sqlite", env=env)
z.install(app)            # /auth/login, /auth/callback, /abmelden
z.check_startup(host)     # pocket-id auf 0.0.0.0 ist erlaubt
```

- Jede Seite und jede Aktion hängt an einer Abhängigkeit `person`. Hosted ist das
  `z.require`, standalone eine Funktion, die die feste lokale Identität liefert.
- Ohne Sitzung:
  - Seiten (GET) leiten mit 303 zu `/auth/login?next=…` weiter, wie heute die Pforte.
  - HTMX-Anfragen bekommen 200 mit `HX-Redirect`, sonst tauscht HTMX die Login-Seite in einen Kartenausschnitt.
  - Andere Anfragen (`/teilen` aus einem Kurzbefehl) bekommen 401 mit einem Satz Text.
- Ohne Login erreichbar sind nur `/healthz`, `/manifest.webmanifest`, `/sw.js`,
  `/gefuehl/static/*`, `/statisch/*` und `/gefuehl/offline`. Diese Liste steht als
  Konstante im Code und wird in einem Test aufgezählt.
- Der OIDC-Client in Pocket ID bleibt derselbe: Die Callback-URL
  `https://ticketdepot.rmhdvn.de/auth/callback` ändert sich nicht. Client-ID und Secret
  stehen weiter nur in `.env`.
- „Abmelden“ kommt ins Kontomenü (`konto_extra`), nur hosted.
- Sitzungen der Pforte (`pforte.sqlite`) werden nicht übernommen: einmal neu anmelden.

## 4. Seitenstruktur: das Telefon zuerst

Die Shell von gefuehl liefert die Tab-Leiste unten (Telefon), die Seitenleiste ab
840 px, die Kopfleiste mit Hell/Dunkel-Knopf und Kontomenü sowie die sicheren Ränder.
Ticketdepot baut keine eigene Navigation daneben.

### 4.1 Bereiche (4 von höchstens 5, Symbole aus `gefuehl.ICONS`)

| Bereich | Pfad | Symbol | Inhalt |
|---|---|---|---|
| **Offen** | `/` | `heute` | Startansicht. Oben eine flache Zeile „Offen: 2 Anträge, 37,40 €“ statt drei Kacheln. Darunter die Karten, bei denen etwas zu tun ist: Frage, Wahl, Antrag bereit, Ankunft fehlt, bald fällige Frist. Heute unterwegs steht ganz oben. |
| **Vorrat** | `/vorrat` | `karte` | Tickets für später, mit Routensuche „Hast du ein Ticket für …“. Nachweis-PDF, Nachweis-Bild, „Ticket genutzt“. |
| **Beantragt** | `/beantragt` | `geld` | Anträge mit Ausgang: ausgezahlt oder abgelehnt. |
| **Alle** | `/alle` | `liste` | Alle Fahrten. Suche (`/`-Taste), Filter Ergebnis/Verspätung/bald fällig, „Anstehend“ als Filter. Die Überschrift nennt den Filter. |

Weitere Seiten liegen außerhalb der Leiste. Die Kopfleiste hat dort einen
Zurück-Pfeil (`back=`), es sind echte Seiten.

| Seite | Pfad | Erreichbar über |
|---|---|---|
| Fahrt | `/fahrt/{id}` | Tippen auf eine Karte |
| Antrag stellen | `/fahrt/{id}/antrag` | Hauptknopf der Karte „Entschädigung beantragen“ |
| Tickets hinzufügen | `/import` | Knopf „Tickets hinzufügen“ (Symbol `plus`) in der Kopfzeile von Offen und Alle; Taste `n` |
| Info & Quellen | `/info` | Kontomenü |

„Tickets hinzufügen“ wird kein eigener Bereich, sondern ein Knopf in der Kopfzeile
(F5). Import ist selten, eine Aktion und kein Ort.

### 4.2 Erster Bildschirm auf dem Telefon (375 × 812)

Die Konvention `hauptsache-auf-dem-ersten-bildschirm` verlangt: Auf 375 × 812 ist die
erste offene Fahrt mit ihrer Hauptaktion ohne Scrollen zu sehen. Heute verdecken Kopf
mit vier Knöpfen, drei Kacheln, fünf Tabs und Filter alles. Neu:

```
┌ Kopfleiste: [Launchpad]           [Hell/Dunkel] [Konto] ┐   ← safe-area-inset-top
│ Offen                                  [+ Hinzufügen]   │   h1, links
│ 2 Anträge bereit · 37,40 €  ·  1 Frage                   │   eine Zeile, Flächenstufe
│ ┌ Karte ───────────────────────────────────────────────┐ │
│ │ Mo, 14.08.2026 · Hamburg Hbf nach Berlin Hbf          │ │
│ │ 74 min zu spät am Ziel                                │ │
│ │ 25 % Entschädigung: 12,35 €                           │ │
│ │ [ Entschädigung beantragen ]   ← einziger gefüllter   │ │
│ │ Frist 14.11.2026                                      │ │
│ └───────────────────────────────────────────────────────┘ │
│ ┌ nächste Karte …                                        │
├ Tab-Leiste: Offen · Vorrat · Beantragt · Alle ──────────┤   ← safe-area-inset-bottom
```

(Die Werte sind Platzhalter wie in `testdaten/`, keine echten Tickets.)

- Je Karte höchstens ein gefüllter Knopf (`gf-knopf--haupt`), je Ansicht genau einer:
  der der obersten Karte. Die Hauptaktionen der übrigen Karten sind umrandet.
- Die Karte zeigt nur, was man zum Handeln braucht. Teilstrecken, Auftrag, Tarif,
  Quellen und „Angaben bearbeiten“ stehen auf `/fahrt/{id}` (`lesen-vor-bearbeiten`).
- Die Ja/Nein-Frage („Bist du gefahren?“) wird zu zwei großen Antwortzeilen
  (`k.zeile`, 56 px), je mit dem Betrag. Erklärungen und Regel-Links stehen darunter
  in einem `<details>` „Warum?“.

### 4.3 Aktionen mit HTMX

Jede Aktion ist ein `<form method="post">`. Ohne Skript lädt sie die ganze Seite neu.
Mit HTMX (`hx-post`, `hx-target` = die Karte, `hx-swap="outerHTML"`) wird nur die Karte
getauscht, und die Zusammenfassungszeile und die Zähler werden per `hx-swap-oob` neu
gezeichnet (`speichern-wird-bestaetigt`).

| Heute (`call(...)`) | Neu |
|---|---|
| `update(id, {ridden})`, `update(id, {choice})` | `POST /fahrt/{id}/antwort`, `POST /fahrt/{id}/wahl` |
| `report`, `to_vorrat`, `reset_answer`, `mark_used`, `mark_claimed` | `POST /fahrt/{id}/meldung`, `/vorrat`, `/antwort-zuruecksetzen`, `/genutzt`, `/beantragt` |
| `update(id, {claim_status, claim_date, claim_amount, controlled, notes, manual_arrival})` | `POST /fahrt/{id}/angaben` (ein Formular) |
| `add_evidence`, `remove_evidence` (Base64 in JSON) | `POST /fahrt/{id}/nachweis` (multipart), `POST /fahrt/{id}/nachweis/entfernen` |
| `delete_ticket` | `POST /ticket/{auftrag}/loeschen`, mit Bestätigungsseite statt `confirm()` |
| `check(id)`, `due_checks()` | Hintergrund-Arbeiter, siehe 5.3 |
| `import_pdf` (Base64), `import_downloads` | `POST /import` (multipart, mehrere Dateien), `POST /import/downloads` (nur standalone) |
| `quit` | `POST /beenden` (nur standalone) |
| `claim_info` | Seite `/fahrt/{id}/antrag` |

Die Routen rufen dieselben Methoden von `Api` auf. Die Logik bleibt in `api.py` und
`rules.py`, die Routen formen nur Ein- und Ausgabe um. `Api.import_pdf` bekommt eine
Schwester `import_bytes(name, data)`, damit nicht erst nach Base64 und zurück
gerechnet wird. `import_pdf` bleibt für `/teilen`, bis Schritt 9 aufräumt.

`confirm()`-Dialoge werden zu Bestätigungsseiten oder `<details>`-Rückfragen (Löschen,
In den Vorrat, Nachweis-Bild entfernen, Beenden).

## 5. Server und Desktop

### 5.1 Aufbau

```
ticketdepot/
  web/
    __init__.py      create_app(modus, daten, env) -> FastAPI
    sicherheit.py    Host-Prüfung, CSRF-Token, Origin-Prüfung (Middleware)
    seiten.py        GET-Seiten (Offen, Vorrat, Beantragt, Alle, Fahrt, Antrag, Import, Info)
    aktionen.py      POST-Routen aus 4.3
    downloads.py     /ticket/{auftrag}.pdf, /proof/{id}.pdf, /evidence/{id}.jpg, /ics/…
    teilen.py        POST /teilen
    pruefer.py       Hintergrund-Arbeiter für Verspätungen
    texte.py         TEXTE für gefuehl (de)
    templates/       Jinja, jede Seite erbt gefuehl/base.html
    statisch/        htmx.min.js (feste Version, Prüfsumme), ticketdepot.js, App-Symbole
  __main__.py        Start (Standalone und Container)
  menubar.py         unverändert
```

Die Pfade der Downloads bleiben gleich (`/ticket/…`, `/proof/…`, `/evidence/…`,
`/ics/…`). Gespeicherte Links und Kalendereinträge zeigen damit weiter auf das
Richtige.

### 5.2 Sicherheit im Standalone-Modus (wie heute, neu verdrahtet)

Andere Webseiten im selben Browser können Anfragen an `127.0.0.1` schicken.
Deshalb gilt weiter, als eine Middleware vor allen Routen:

1. **Host-Prüfung** gegen DNS-Rebinding. Erlaubt sind `127.0.0.1:<port>`,
   `localhost:<port>` und hosted die Namen aus `TICKETDEPOT_HOSTS`. Sonst 403.
2. **CSRF:** Ein Token pro Start (`secrets.token_urlsafe(24)`) steht als
   `<meta name="csrf">` in der Seite und geht bei HTMX als Kopfzeile mit
   (`hx-headers` am `<body>`), bei reinen Formularen als verstecktes Feld. Jedes POST
   ohne passendes Token bekommt 403.
   - Nach einem Neustart sind offene Seiten veraltet. HTMX bekommt dann `HX-Refresh`
     statt einer stillen 403.
3. **Origin-Prüfung:** Ein POST mit fremdem `Origin` wird abgelehnt.
4. **Ausnahmen ohne Token**, nur mit Origin-Prüfung:
   - `POST /teilen`: Ein Kurzbefehl kennt kein Token, schickt aber auch keinen `Origin`.
   - `POST /gefuehl/praeferenz`: Die Route und ihr Formular kommen aus gefuehl und tragen kein Token. Ein Angriff könnte höchstens die Farbe umstellen.

Hosted gelten dieselben vier Punkte. Dazu kommt das Sitzungscookie von zugang
(`HttpOnly`, `SameSite=Lax`, `Secure`).

### 5.3 Verspätungen: vom Browser auf den Server

Heute ruft der Browser `due_checks()` auf und dann `check(id)`, nacheinander, 20 bis
60 s je Fahrt. Schließt man das Fenster (auf dem Telefon: App wechseln), bricht der
Abruf ab. Neu:

- Ein Arbeiter-Thread in der App holt Fahrten aus einer Warteschlange und ruft
  `Api.check` auf, eine nach der anderen. `Api` hat schon ein Lock, und der
  Netzabruf läuft außerhalb davon.
- Wann es losgeht:
  - nach dem Start, mit `due_checks()`;
  - nach jedem Import;
  - „Verspätung prüfen“ auf einer Karte;
  - „Alle prüfen“ auf der Seite Alle.
- Die Seite zeigt eine Statuszeile („Verspätungen werden abgerufen … 2 von 5“). Sie
  fragt per HTMX alle 3 s nach (`hx-trigger="every 3s"`), solange der Arbeiter läuft,
  und tauscht danach die betroffenen Karten.
- Hosted läuft der Abruf weiter, wenn das Telefon gesperrt wird.

### 5.4 Prüfung nach ADR 0002: Braucht ticketdepot ein JS-Frontend?

| Was `app.js` macht | Serverseitig möglich? |
|---|---|
| Liste, Tabs, Filter, Suche | ja: Seiten mit Query-Parametern (`/alle?q=…&band=…`), Suche mit `hx-get` und Verzögerung |
| Karte je Zustand | ja: Jinja-Makro je `verdict.state` |
| Aktionen | ja: Formulare und HTMX |
| Antragsassistent mit Kopieren | Seite: ja. Kopieren in die Zwischenablage geht nur mit JS, als Verbesserung: ohne Skript steht der Text markierbar da. |
| „Zurück von bahn.de?“ beim Fensterfokus | als Hinweis auf der Antragsseite, ohne Fokus-Ereignis. Zusätzlich kann `ticketdepot.js` ihn hervorheben. |
| Drag & Drop am Desktop | Verbesserung in `ticketdepot.js`. Ohne Skript geht der Dateiauswahl-Knopf. |
| Verspätungsabruf | besser auf dem Server (5.3) |
| Thema in `localStorage` | entfällt: Cookie von gefuehl |
| Teilen-Parkplatz im Service Worker | entfällt (7, F2) |

**Ergebnis:** kein JS-Frontend. `statisch/ticketdepot.js` hat unter 80 Zeilen und drei
Aufgaben (Kopieren, Drag & Drop, Rückkehr-Hinweis). Alles geht auch ohne das Skript.

### 5.5 Start, Tray, Beenden (standalone)

- `__main__.py` behält:
  - die Argumente (`--port`, `--no-open`, `--no-tray`, `--data`, `--import`);
  - den festen Port 8775 mit Port-Datei;
  - die Erkennung einer laufenden Instanz. Sie fragt heute `/api/ping`; die Route bleibt mit derselben Antwort `{"app": "ticketdepot", "version": …}`. Sonst würde eine alte laufende Version beim Update nicht erkannt.
- uvicorn statt `ThreadingHTTPServer`. Ein Adapter `Laufzeit` gibt `menubar.run()` und
  pystray, was sie heute vom `Server` brauchen:
  - `serve_forever()` → `uvicorn.Server.run()`
  - `shutdown()` → `should_exit = True` und auf das Ende warten
  - `url`, `port`, `on_quit`
  
  `menubar.py` bleibt unverändert. Der Adapter bekommt die Tests, die heute
  `test_quit_really_ends_serve_forever` abdeckt.
- `POST /beenden`: Bestätigungsseite „Ticketdepot beenden? Deine Daten bleiben
  gespeichert.“. Danach eine Seite „Ticketdepot ist beendet“, dann
  `laufzeit.quit_soon()`. Im Kontomenü, nur standalone.
- uvicorn bekommt `host="127.0.0.1"`. `check_listen` bleibt vor dem Start, mit
  demselben Text. `TICKETDEPOT_ONLY_THIS_COMPUTER` wird überflüssig, sobald hosted
  zugang die Prüfung übernimmt (`z.check_startup`).

### 5.6 PyInstaller und Release

- In `packaging/ticketdepot.spec` kommen dazu:
  - `collect_data_files("gefuehl")` für Vorlagen, CSS, `texte/de.json` und die SW-Vorlage;
  - `ticketdepot/web/templates` und `statisch`;
  - als `hiddenimports` die Module, die uvicorn dynamisch lädt (`uvicorn.loops.auto`, `uvicorn.protocols.http.auto`, `uvicorn.lifespan.on`).
- `excludes` bekommt `zugang`, `authlib` und `argon2`: Der Desktop-Build enthält keinen
  Login-Code. Ein Test prüft, dass der Standalone-Pfad zugang nicht importiert.
- gefuehl kommt wie zugang als Wheel nach `vendor/` mit Prüfsumme in `SHA256SUMS`.
  `release.yml` installiert es vor dem Bauen mit `pip install --no-deps` nach
  `sha256sum -c`.
- HTMX wird nicht aus einem CDN geladen (`kein-cdn`). Eine feste Version liegt in
  `web/statisch/` (2.0.4, dieselbe Datei wie in Bindung). Die Prüfsumme steht in
  `tests/test_vendor.py`, nicht in `vendor/SHA256SUMS`: Das Dockerfile prüft `vendor/`,
  bevor `ticketdepot/` im Image liegt. Eintrag in `THIRD_PARTY_NOTICES.md` (0BSD).
- Der Probestart in `release.yml` fragt weiter `/api/ping`.
- Die Größe der .exe/.app wächst um FastAPI, Starlette, Pydantic und uvicorn. Das wird
  gemessen und im PR genannt.

## 6. Critique-Befunde (24/40) und wie der Plan sie abdeckt

| Befund | Maßnahme | Prüfung |
|---|---|---|
| „Beenden“ und „Aus Downloads“ auch hosted | nur standalone gerendert **und** registriert (3) | Test: hosted kein Text, Route 404 |
| gefuehl-Shell fehlt | jede Seite erbt `gefuehl/base.html` | Test: jede Seite hat `gf-leiste` und `gf-seitenleiste` mit denselben vier Bereichen |
| erster Bildschirm auf dem Telefon schwach | 4.2: eine Zeile statt Kacheln, Hauptaktion oben, Details auf eigene Seite | manuell bei 375 × 812 (Screenshot im PR), Konvention `hauptsache-auf-dem-ersten-bildschirm` |
| Text ≥ 16 px | nur Klassen von gefuehl, keine eigenen `font-size` unter `1rem`; eigenes CSS nur für Layout | Test: `ticketdepot.css` hat keine `font-size` unter `1rem` und keine `px`-Schriftgrößen |
| Touch-Ziele ≥ 44 px | Knöpfe, Links in Zeilen und Felder aus `komponenten.html`; Textlinks wie „Antwort ändern“ werden `gf-knopf--text` mit `min-height: var(--ziel)` | Test: jedes `<button>`, `<a class="…knopf…">` und `<input>` in den gerenderten Seiten trägt eine gefuehl-Klasse mit Mindesthöhe |
| Fokusring | kommt aus `gefuehl.css`; ticketdepot schreibt nie `outline` | Test: kein `outline` in `ticketdepot.css` |
| `safe-area-inset-top` | kommt aus der Shell (`viewport-fit=cover`, alle vier Seiten); die eigene Kopfleiste von heute entfällt | Test: `viewport-fit=cover` in jeder Seite; manuell auf iPhone mit Notch |
| Darstellung über Cookie statt `localStorage` | `/gefuehl/praeferenz`, `data-modus` serverseitig am `<html>`; das Skript im `<head>` entfällt | Test: kein `localStorage` in Vorlagen und JS; jede Seite rendert in `dunkel`, `hell`, `system` |
| gefuehl-Symbole statt Glyphen | ◐ ☀ ☾ ✕ ‹ › ↗ → werden ersetzt (Tabelle unten) | Test: keine dieser Zeichen in Vorlagen, `texte.py` und `rules.py`-Texten, die angezeigt werden |
| Datum TT.MM.JJJJ | ein Jinja-Filter `datum` (`14.08.2026`), `tag` (`Mo, 14.08.2026`), `uhrzeit` (`14:05`); `dayLabel` ohne Jahr entfällt | Test: Regex über alle gerenderten Seiten mit Testdaten findet kein `TT.MM.` ohne Jahr und kein ISO-Datum im Text |

**Glyphen und ihr Ersatz:**

| Heute | Wo | Neu |
|---|---|---|
| ◐ ☀ ☾ | Thema-Knopf | Umschalter der Shell (`sonne`/`mond`), System im Kontomenü |
| ✕ | Dialog schließen | entfällt: Antrag und Info sind Seiten mit Zurück-Pfeil (`zurueck`) |
| ‹ › | „Details ›“ | ganze Karte ist ein Link auf `/fahrt/{id}`; ohne Pfeilzeichen |
| ↗ | externe Links | Wort statt Zeichen: „bahn.de öffnen (neues Fenster)“. Das Symbol `extern` kommt erst mit gefuehl 0.7.0, als eigene Aufgabe nach diesem Neubau (F6) |
| → | Route „A → B“ | „A nach B“ im Text; im Antragsfeld „Gebuchte Züge“ bleibt der Text von `api.claim_info` vorerst gleich (kopierter Text für bahn.de, nicht Oberfläche) |
| · | Trenner | bleibt: ein Satzzeichen, kein Symbol |

## 7. Import-Wege

| Weg | Standalone | Hosted (Pocket ID) |
|---|---|---|
| **PDF hochladen** (`/import`, `<input type="file" multiple>`) | geht | geht; auf dem iPhone holt die Dateiauswahl das PDF aus der Dateien-App |
| **Drag & Drop** | geht (`ticketdepot.js`, sonst Knopf) | geht am Desktop-Browser |
| **Aus Downloads** | geht, `~/Downloads`, Muster wie heute | **fehlt**; der Eingangsordner wird nicht mehr eingebunden (F4) |
| **Teilen auf Android** (Manifest `share_target`, `POST /teilen`) | geht nicht (kein HTTPS, keine Installation über `127.0.0.1` vom Telefon) | geht, solange die Pocket-ID-Sitzung lebt (24 h). Sonst leitet der Server zum Login, und die geteilten Dateien sind weg: neu teilen (F2). |
| **iPhone-Kurzbefehl** | **gestrichen** (F1): keine Anleitung mehr im README | **gestrichen** (F1): Der Kurzbefehl hätte keine Pocket-ID-Sitzung; `/teilen` ohne Sitzung gibt 401 |
| **`--import <ordner>`** beim Start | geht | Massenimport (F4): `docker compose exec ticketdepot python -m ticketdepot --import /pfad` (Wartung, keine Oberfläche) |

`manifest.webmanifest` kommt aus `gefuehl.manifest()`. `share_target` wird vor der
Auslieferung in das Wörterbuch eingetragen, weil gefuehl 0.6.0 keinen Parameter dafür
hat. Dazu kommen `shortcuts` (Offen, Vorrat, Alle, Tickets hinzufügen) fürs Launchpad.

Der Service Worker von gefuehl reicht Formulare durch (nur `navigate`-Anfragen, nichts
zwischengespeichert). Der Teilen-Parkplatz von heute (`ticketdepot-geteilt`) entfällt.
Gründe:

- Die Konvention `offline-helfer-ohne-personendaten` verbietet Personendaten im
  Zwischenspeicher, und ein geparktes Ticket-PDF ist eines.
- Ein eigener Service Worker widerspräche `Der Service Worker kommt aus der Vorlage
  von gefuehl`.

Der Preis: Teilen bei abgelaufener Sitzung verliert die Dateien. Rahul nimmt das hin
und teilt dann neu (F2). `POST /teilen` bleibt nur für Android; die Ausnahme vom
Token (5.2) gilt weiter, weil das System beim Teilen kein Token mitschickt.

## 8. Datenmodell und Datenordner

**Unverändert:**

- `store.py` (Schema-Version 3, keine neue Migration);
- `data_dir()` (`~/Library/Application Support/Ticketdepot`, `%APPDATA%\Ticketdepot`, `/daten` im Container);
- `ticketdepot.sqlite`, `pdfs/`, `evidence/`;
- der Cache der Verspätungsdaten;
- die Port-Datei.

**Neu:**

- `zugang.sqlite`, nur hosted: Nutzer und Sitzungen von zugang.
- Das Cookie `gefuehl` im Browser.

**Weg:**

- `pforte.sqlite`, hosted, nach der Umstellung; eine Woche aufheben, dann löschen.
- `localStorage.theme` im Browser: wird ignoriert. Die erste Ansicht ist danach Dunkel,
  die Vorgabe von gefuehl (ADR 0002, Q14).

Ein Test öffnet eine Datenbank, die mit dem heutigen Stand angelegt wurde (Fixture aus
`testdaten/`, kein echtes Ticket). Er prüft, dass die neue App sie liest,
dieselbe Übersicht liefert und `PRAGMA user_version` nicht ändert.

**Rückweg:** Das Datenformat bleibt gleich. Deshalb kann jederzeit die alte Version
(0.1.x) wieder auf denselben Datenordner starten, am Desktop wie im Container
(altes Image-Tag).

## 9. Migration auf dem Heimserver (Compose und Caddy)

Review-Stopp nach `homeserver/CLAUDE.md`: Login und Netzwerk ändern sich. Die Befehle
führt Rahul aus. Vorbereitet wird ein Zweig im Repository `homeserver` mit:

- einer Anleitung `docs/ticketdepot-zugang-in-der-app.md` im Stil von
  `health-ticketdepot-pocket-id.md`;
- dem Diff an `docker-compose.yml`, `caddy/Caddyfile` und `.env.example`;
- dem Diff an `scripts/pocket_id_groups.py`, falls nötig (Gruppe und Client bleiben, also voraussichtlich keiner).

**Compose, Dienst `ticketdepot` neu:**

```yaml
ticketdepot:
  build: ../Delaybahn_fork
  image: homeserver/ticketdepot:local
  restart: unless-stopped
  # kein ports: mehr (F3); heute "127.0.0.1:8790:8790"
  volumes:
    - ./data/ticketdepot:/daten
    # der Mount data/ticketdepot-inbox entfällt (F4)
  environment:
    TICKETDEPOT_LOGIN: pocket-id
    TICKETDEPOT_OIDC_ISSUER: ${TICKETDEPOT_OIDC_ISSUER:-}
    TICKETDEPOT_OIDC_CLIENT_ID: ${TICKETDEPOT_OIDC_CLIENT_ID:-}
    TICKETDEPOT_OIDC_CLIENT_SECRET: ${TICKETDEPOT_OIDC_CLIENT_SECRET:-}
    TICKETDEPOT_PUBLIC_URL: ${TICKETDEPOT_PUBLIC_URL:-}
    TICKETDEPOT_HOSTS: ticketdepot.rmhdvn.de,ticketdepot:8790,127.0.0.1:8790
  healthcheck:
    test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8790/healthz', timeout=5)"]
```

- Der Dienst `ticketdepot-pforte` und sein Profil fallen weg.
- `TICKETDEPOT_ONLY_THIS_COMPUTER` fällt weg.
- In `.env` ändern sich die Werte nicht, nur wer sie liest. `ticketdepot-pforte` wird
  aus `COMPOSE_PROFILES` gestrichen.

**Caddy:**

```
ticketdepot.rmhdvn.de {
	import netcup_tls
	reverse_proxy ticketdepot:8790
}
```

**Reihenfolge der Umstellung:** in einem Zug, weil sich Pforte und App sonst das
Cookie `ticketdepot_zugang` mit verschiedenen Sitzungsspeichern teilen. Caddy würde
`/auth/*` zur Pforte schicken, die App fände die Sitzung nicht: Endlosschleife.

1. `scripts/backup.sh`.
2. `git -C ~/Projects/Delaybahn_fork merge --ff-only <zweig>` und
   `git -C ~/Projects/homeserver merge --ff-only <zweig>`.
3. `docker compose build ticketdepot`. Das alte Image läuft weiter.
4. `docker compose up -d --remove-orphans ticketdepot` (die Pforte stoppt), sofort
   danach `docker compose restart caddy`. Ausfall: Sekunden.
5. Prüfen:
   - MacBook mit Tailscale: `https://ticketdepot.rmhdvn.de` → Passkey → Offen.
   - Ohne Sitzung (privates Fenster): Login-Seite, nicht die App.
   - `curl -s -o /dev/null -w '%{http_code}' https://ticketdepot.rmhdvn.de/alle` ohne Cookie: `303`.
   - Launchpad zeigt die Kachel mit den Verknüpfungen aus dem Manifest.
   - Android: PDF teilen.
6. **Rückweg:** `git -C ~/Projects/homeserver revert` des Zweigs, altes Image
   (`docker image tag` vor Schritt 3 als `homeserver/ticketdepot:vor-neubau` sichern),
   `docker compose up -d`, `restart caddy`. Die Daten sind dieselben (8).

Danach `data/ticketdepot/pforte.sqlite` nach einer Woche löschen. Die
Launchpad-Einträge in `startseite` brauchen keine Änderung, solange das Manifest unter
`ticketdepot:8790/manifest.webmanifest` liegt.

## 10. Reihenfolge in kleinen, einzeln mergebaren Schritten

Jeder Schritt hält `main` lauffähig, am Desktop und im Container, und hat eigene Tests.
Bis Schritt 7 bleibt die alte Oberfläche unter `/` erreichbar. Die neuen Seiten wachsen
daneben unter ihren endgültigen Pfaden.

| # | Schritt | Fertig, wenn |
|---|---|---|
| 0 | **Abhängigkeiten.** gefuehl-0.6.0-Wheel und HTMX nach `vendor/`/`statisch/`, Prüfsummen, `requirements.txt`/`.lock` um FastAPI, uvicorn, Jinja2, python-multipart ergänzt (Versionen wie gefuehl sie pinnt). Keine Verhaltensänderung. | `pip check`, `sha256sum -c`, alle alten Tests grün |
| 1 | **FastAPI trägt die alte Oberfläche.** `web/` mit Sicherheits-Middleware (5.2), Downloads, `/api/ping`, `/teilen` und einer Brücke `POST /api/<methode>`, die die alte `ui/` unverändert bedient. `__main__.py` startet uvicorn über den Adapter `Laufzeit`. Tray, Menüleiste und Beenden gehen wie bisher. PyInstaller-Spec angepasst. `server.py` gelöscht, `test_server.py` gegen die neue App umgeschrieben (jeder Fall bleibt). | Probestart des gebauten Pakets in `release.yml` auf macOS und Windows grün; manuell: Tray → Öffnen, Beenden aus Seite und Menü |
| 2 | **zugang in der App, Pforte weg.** Modus hosted (3.1), `/healthz`, Dockerfile mit einem Prozess. Die alte Oberfläche bekommt `{{HOSTED}}` und blendet Beenden/Aus Downloads aus (der erste Critique-Befund ist damit schon hier erledigt). `pforte.py` und `test_pforte.py` gelöscht. Zweig in `homeserver` (9). | Tests: ohne Sitzung 303/401, mit Gruppe 200, ohne Gruppe nicht; hosted kein Beenden. Umstellung nach 9 durch Rahul |
| 3 | **Shell und Grundgerüst.** `Gefuehl(...)` mit den vier Bereichen, Manifest mit `shortcuts` und `share_target`, SW von gefuehl, Darstellungs-Cookie, Filter `datum`/`tag`/`uhrzeit`, App-Symbole. Seite **Alle** nur lesend: Karten als Jinja-Makros für jeden `verdict.state`. | Konventionstests aus 12.2 für diese Seite; Screenshot 375 × 812 und 1280 × 800 im PR |
| 4 | **Fahrt-Seite und Aktionen.** `/fahrt/{id}` mit Teilstrecken, Fakten, Quellen, „Angaben bearbeiten“, Löschen. Alle POST-Routen aus 4.3 außer Import und Verspätung, mit HTMX-Tausch und `hx-swap-oob`. | Je Aktion ein Test über `TestClient` (Formular rein → Karte raus, Zustand in der DB) |
| 5 | **Antrag stellen.** `/fahrt/{id}/antrag` aus `claim_info`, Kopierknöpfe (`ticketdepot.js`), „Antrag abgeschickt“. | Test: alle Felder aus `claim_info` stehen auf der Seite; ohne JS markierbar |
| 6 | **Vorrat und Beantragt.** Routensuche, Nachweis-PDF, Nachweis-Bild (multipart), „Ticket genutzt“, Ausgang ausgezahlt/abgelehnt. | Tests wie heute in `test_api.py`, nun über HTTP |
| 7 | **Offen, Import, Verspätungen, Umschalten.** Startansicht (4.2), `/import` mit Upload, Drag & Drop, Aus Downloads (nur standalone), Hilfe zum Teilen auf Android (kein Kurzbefehl, F1). Wörter statt fehlender Symbole (F6). Arbeiter für Verspätungen (5.3). `/` zeigt jetzt Offen, `/info`, Beenden im Kontomenü. **Die alte `ui/` und die Brücke `/api/<methode>` werden gelöscht** (außer `/api/ping`). | Alle Konventionstests über alle Seiten; manuell auf iPhone und Android (12.3); `__version__` = 0.2.0 (F7) |
| 8 | **Aufräumen und Doku.** README: Telefon-Abschnitt neu, Anleitung zum iPhone-Kurzbefehl gestrichen (F1), Massenimport mit `--import` beschrieben (F4). SPEC, CHANGELOG „Unveröffentlicht“ (Kurzbefehl entfällt, Dunkel als Vorgabe), THIRD_PARTY_NOTICES. `Api.import_pdf` (Base64) weg; `/teilen` nutzt `import_bytes`. | Release 0.2.0 nach Rahuls Ja (F7) |

Schritt 2 kann auch nach 7 kommen, wenn Rahul den Heimserver erst mit der fertigen
Oberfläche umstellen will. Er hängt nur an Schritt 1.

## 11. Entscheidungen (Rahul, 05.12.2026)

Rahul hat jede Frage mit dem Vorschlag beantwortet.

| # | Frage | Entscheidung | Wo im Plan |
|---|---|---|---|
| F1 | iPhone-Kurzbefehl hosted | **Gestrichen.** Auf dem iPhone geht „Tickets hinzufügen“ über die Dateien-App. Kein eigenes Import-Token. | 3, 7, Schritte 7 und 8 |
| F2 | Teilen auf Android bei abgelaufener Sitzung | **So lassen:** Die Dateien sind nach dem Login weg, neu teilen. Kein Parkplatz im Service Worker, keine Änderung an gefuehl. | 5.4, 7, Risiken |
| F3 | Port `127.0.0.1:8790` auf dem Mac mini | **Nicht mehr veröffentlichen.** Nur Caddy und das Launchpad erreichen die App im Docker-Netz. | 3, 9 |
| F4 | Eingangsordner `data/ticketdepot-inbox` | **Mount gestrichen.** Massenimport per `docker compose exec ticketdepot python -m ticketdepot --import …`. | 7, 9, Schritt 8 |
| F5 | Bereiche | **Offen · Vorrat · Beantragt · Alle.** „Anstehend“ ist ein Filter in Alle, heutige Fahrten stehen oben in Offen, „Tickets hinzufügen“ ist ein Knopf in der Kopfzeile. | 4.1, Schritte 3 und 7 |
| F6 | Fehlende Symbole in gefuehl 0.6.0 | **Erst Wörter.** Keine Glyphen, keine eigenen Symbole. gefuehl 0.7.0 mit `extern`, `kalender`, `herunterladen`, `hochladen`, `kopieren`, `beenden` ist eine eigene Aufgabe nach dem Neubau. | 6, Schritt 7 |
| F7 | Version | **0.2.0.** | Schritte 7 und 8 |

Offen ist damit nichts mehr, was die Schritte aufhält. Eine Rückfrage kann nur noch der
Gerätetest zum Android-Teilen auslösen (13).

## 12. Teststrategie

### 12.1 Bleibt unverändert

`test_rules.py`, `test_delays.py`, `test_disruptions.py`, `test_ticket_pdf.py`,
`test_calendar_ics.py`, `test_release_notes.py`, `test_menubar.py` und der größte Teil
von `test_api.py`. Die Logik ändert sich nicht. Diese Tests sind der Beweis.

### 12.2 Neu, über `fastapi.testclient.TestClient`, in beiden Modi parametrisiert

- **Sicherheit** (aus `test_server.py` übertragen, jeder Fall bleibt):
  - fremder Host → 403;
  - POST ohne Token → 403;
  - fremder Origin → 403;
  - interne Methoden nicht erreichbar;
  - `/teilen` ohne Token mit fehlendem Origin geht, mit fremdem nicht;
  - Start auf `0.0.0.0` ohne Login bricht ab.
- **Hosted:**
  - Seiten ohne Sitzung → 303 zu `/auth/login?next=…`;
  - HTMX ohne Sitzung → `HX-Redirect`;
  - `/teilen` ohne Sitzung → 401;
  - mit Gruppe 200, ohne Gruppe nicht. Die Fakes sind dieselben wie in `test_pforte.py` heute, Sitzungen direkt im Store von zugang;
  - die öffentliche Liste (3.1) ist genau die erwartete.
- **Modus:**
  - hosted enthält keine Seite „Beenden“ oder „Aus Downloads“, und `POST /beenden` sowie `POST /import/downloads` geben 404;
  - standalone importiert `zugang` nicht (`sys.modules`).
- **Konventionen**, über alle Seiten mit den Testtickets aus `testdaten/`:
  - jede Seite erbt die Shell;
  - genau eine `h1`, und `<title>` nennt dasselbe;
  - höchstens ein `gf-knopf--haupt`;
  - keine Glyphen aus 6;
  - Datumsformat;
  - kein `localStorage`;
  - kein Hex in eigenem CSS;
  - keine `font-size` unter `1rem`;
  - kein `outline`;
  - `viewport-fit=cover`;
  - jedes Feld hat ein `<label>`;
  - jede Seite rendert in `dunkel`, `hell` und `system`.
- **Daten:** Die alte Datenbank wird gelesen, `user_version` bleibt 3 (8).
- **Arbeiter:** Warteschlange mit gefälschtem `check_legs`; Status zählt richtig, ein
  Fehler bei einer Fahrt hält die nächste nicht auf.
- **Laufzeit-Adapter:** `shutdown()` beendet `serve_forever()` wirklich (wie heute
  `test_quit_really_ends_serve_forever`).

### 12.3 Manuell, mit Screenshot im PR

- Telefon 375 × 812, hell und dunkel: Offen, Fahrt, Antrag, Vorrat, Import.
- Desktop 1280 × 800: Seitenleiste.
- iPhone als Home-Bildschirm-App: Notch, Home-Balken, kein Zoom in Felder.
- Android: Teilen aus Mail.
- Gebaute App auf macOS und Windows: Start, zweiter Start, Tray, Beenden.

## 13. Risiken

| Risiko | Folge | Gegenmittel |
|---|---|---|
| PyInstaller und uvicorn: dynamische Importe fehlen im Paket | App startet am Desktop nicht, Tests grün | Probestart in `release.yml` (gibt es schon), `hiddenimports` in Schritt 1; Schritt 1 ändert sonst nichts Sichtbares |
| Windows-Virenscanner bei größerer .exe | mehr Fehlalarme | `.zip`-Ausweg bleibt; Größe im PR nennen |
| Cookie-Kollision Pforte/App bei schrittweiser Umstellung | Login-Schleife | Umstellung in einem Zug (9) |
| SameSite=Lax beim Android-Teilen | Das Teilen-POST kommt vom System. Schickt Chrome das Sitzungscookie nicht mit, endet jedes Teilen beim Login. | in Schritt 2 auf dem Gerät prüfen, bevor die alte Oberfläche geht. Klappt es nicht, Rahul fragen, bevor Schritt 7 die alte Oberfläche löscht: Die Entscheidung F2 ging davon aus, dass nur abgelaufene Sitzungen betroffen sind |
| Neustart macht offene Seiten ungültig (Token pro Start) | stille 403 | `HX-Refresh` statt 403 bei HTMX, klare Seite bei Formularen |
| Verspätungsabruf im Server-Thread blockiert | Seiten werden langsam | eigener Thread, Netz außerhalb des Locks (wie heute), DuckDB-Verbindung je Abruf |
| gefuehl 0.6.0 ändert sich bis zum Ende | Nacharbeit | Version gepinnt; Umstieg auf 0.7.0 ist ein eigener Schritt |
| HTMX-Ausschnitte und Zähler laufen auseinander | ein Hinweis behauptet Falsches | `hx-swap-oob` für Zusammenfassung und Zähler bei jeder Aktion; Test je Aktion prüft beide |
| Großer Umbau ohne Nutzertest | Gewohnte Abläufe fehlen | Tabelle in 4.3 deckt jede `call(...)` von heute ab; Schritt 7 erst nach manuellem Durchlauf aller elf Zustände mit `testdaten/` |
| Standardmodus Dunkel statt „wie das Gerät“ | erste Ansicht anders als gewohnt | im CHANGELOG sagen; Hell/System im Kontomenü |
