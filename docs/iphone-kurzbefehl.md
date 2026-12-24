# Vom iPhone teilen: Kurzbefehl „An Ticketdepot“

Safari kann eine Web-App nicht ins Teilen-Menü eintragen. Ein Kurzbefehl kann es: Er
steht danach im Teilen-Menü jeder App (Mail, DB Navigator, Dateien) und schickt das
geteilte PDF an Ticketdepot. Einmal einrichten, danach sind es zwei Tipps:
**Teilen › An Ticketdepot**.

Die Anleitung wurde noch nicht auf einem Gerät ausprobiert. Die Namen der Aktionen
können je nach iOS-Version etwas anders heißen.

## Vorher: Schlüssel holen

In Ticketdepot oben rechts ins Kontomenü › **Tickets zusenden** ›
**Schlüssel erzeugen**. Der Schlüssel wird nur dieses eine Mal gezeigt: kopieren. Auf
derselben Seite steht die Adresse für den Kurzbefehl (sie endet auf `/eingang`).

## Einrichten (einmal, etwa drei Minuten)

1. App **Kurzbefehle** öffnen, unten **Kurzbefehle**, oben rechts **+**.
2. Oben auf den Namen tippen und **An Ticketdepot** nennen.
3. Unten auf **(i)** (Details) tippen, **Im Share-Sheet anzeigen** einschalten, **Fertig**.
   Oben erscheint „Empfange **Alle** aus dem Share-Sheet“: auf **Alle** tippen und nur
   **Dateien** und **PDFs** angehakt lassen.
4. Aktion hinzufügen: **Wiederholen mit jedem Objekt** (in „Wiederholen mit jedem
   Objekt in **Kurzbefehleingabe**“). So kommt jede Datei einzeln an, auch wenn du
   mehrere auf einmal teilst.
5. In die Wiederholung die Aktion **Inhalte von URL abrufen** ziehen und dort:
   - URL: die Adresse von der Seite, z. B. `https://tickets.example.de/eingang`
   - auf **Mehr anzeigen** tippen, **Methode**: **POST**
   - **Header**: **Neuen Header hinzufügen**, Schlüssel `Authorization`, Wert `Bearer `
     (mit Leerzeichen) und dahinter dein Schlüssel
   - **Hauptteil anfordern**: **Formular**
   - **Neues Feld hinzufügen** › **Datei**, Schlüssel `pdf`, Wert:
     **Wiederholungsobjekt**
6. Nach der Wiederholung (unter **Wiederholung beenden**) die Aktion **Ergebnis
   anzeigen** mit **Wiederholungsergebnisse** hinzufügen.

Ticketdepot antwortet in einer Zeile, zum Beispiel „1 Ticket neu.“ oder
„1 Ticket schon bekannt.“. Ein Ticket, das schon da ist, wird aktualisiert und nicht
doppelt angelegt.

## Wenn es nicht geht

- **Unauthorized:** Der Schlüssel stimmt nicht. Prüfe `Bearer` mit genau einem
  Leerzeichen, oder erzeuge einen neuen Schlüssel.
- **Keine Antwort:** Das Telefon muss den Server erreichen, so wie beim Öffnen der Seite.

## Schlüssel abschalten

Telefon verloren oder Kurzbefehl weitergegeben: **Tickets zusenden** › **Schlüssel
erneuern** oder **Schlüssel abschalten**. Teile den Kurzbefehl nicht: Der Schlüssel steht
darin.
