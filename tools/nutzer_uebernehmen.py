"""Übernimmt die bisherigen Daten (flach im Datenordner) in den Ordner einer Person.

    python tools/nutzer_uebernehmen.py --daten <Datenordner> --nutzer <id> [--ausfuehren]

Standard ist ein Probelauf: es wird nur angezeigt, was kopiert und geändert würde.
Mit --ausfuehren wird nach <daten>/nutzer/<id>/ kopiert: ticketdepot.sqlite (per sqlite3-Backup-API),
pdfs/ und evidence/. Die Originale bleiben unverändert. In der Kopie werden tickets.pdf_path auf
<daten>/nutzer/<id>/pdfs/<Dateiname> umgeschrieben, wenn die Datei dort existiert.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

NUTZER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
DB_NAME = "ticketdepot.sqlite"
ORDNER = ("pdfs", "evidence")


class Fehler(Exception):
    """Abbruch mit einer Meldung für die Person am Terminal."""


@dataclass
class Plan:
    quelle: Path
    ziel: Path
    kopieren: list[str]  # Unterordner, die kopiert werden (existieren in der Quelle)
    fehlen: list[str]  # Unterordner, die in der Quelle fehlen (werden übersprungen)
    umschreiben: list[tuple[str, str]]  # (alter pdf_path, neuer pdf_path)
    unveraendert: list[str]  # pdf_path, dessen Datei am neuen Ort nicht liegt


def pruefe_id(nutzer: str) -> str:
    if not NUTZER_ID.fullmatch(nutzer):
        raise Fehler(
            f"Ungültige Nutzer-ID {nutzer!r}: erlaubt sind 1 bis 64 Zeichen aus A-Z, a-z, 0-9, '_' und '-'."
        )
    return nutzer


def _pdf_pfade(db_pfad: Path) -> list[str]:
    """Alle nicht leeren tickets.pdf_path-Werte aus der Datenbank (nur lesend geöffnet)."""
    uri = f"{db_pfad.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        zeilen = db.execute("SELECT pdf_path FROM tickets WHERE pdf_path IS NOT NULL AND pdf_path <> ''").fetchall()
    return [z[0] for z in zeilen]


def plane(daten: Path, nutzer: str) -> Plan:
    if not daten.is_dir():
        raise Fehler(f"Datenordner fehlt: {daten}")
    quelle = daten / DB_NAME
    if not quelle.is_file():
        raise Fehler(f"Quell-Datenbank fehlt: {quelle}")
    ziel = daten / "nutzer" / nutzer
    if (ziel / DB_NAME).exists():
        raise Fehler(f"{ziel / DB_NAME} existiert schon. Nichts wurde überschrieben; Übernahme abgebrochen.")
    for ordner in ORDNER:
        if (ziel / ordner).exists():
            raise Fehler(f"{ziel / ordner} existiert schon. Nichts wurde überschrieben; Übernahme abgebrochen.")

    umschreiben: list[tuple[str, str]] = []
    unveraendert: list[str] = []
    for alt in _pdf_pfade(quelle):
        name = Path(alt).name
        if (daten / "pdfs" / name).is_file():
            umschreiben.append((alt, str(ziel / "pdfs" / name)))
        else:
            unveraendert.append(alt)
    return Plan(
        quelle=quelle,
        ziel=ziel,
        kopieren=[o for o in ORDNER if (daten / o).is_dir()],
        fehlen=[o for o in ORDNER if not (daten / o).is_dir()],
        umschreiben=umschreiben,
        unveraendert=unveraendert,
    )


def fuehre_aus(plan: Plan, daten: Path) -> None:
    plan.ziel.mkdir(parents=True)
    try:
        with closing(sqlite3.connect(f"{plan.quelle.resolve().as_uri()}?mode=ro", uri=True)) as src, closing(
            sqlite3.connect(plan.ziel / DB_NAME)
        ) as dst:
            src.backup(dst)
        for ordner in plan.kopieren:
            shutil.copytree(daten / ordner, plan.ziel / ordner)
        with closing(sqlite3.connect(plan.ziel / DB_NAME)) as db:
            for alt in _pdf_pfade(plan.ziel / DB_NAME):
                neu = plan.ziel / "pdfs" / Path(alt).name
                if neu.is_file():
                    db.execute("UPDATE tickets SET pdf_path = ? WHERE pdf_path = ?", (str(neu), alt))
            db.commit()
    except Exception:
        shutil.rmtree(plan.ziel)  # nur der eben angelegte Zielordner, damit ein erneuter Lauf sauber startet
        raise


def ausgeben(plan: Plan, ausfuehren: bool) -> None:
    print("Übernahme (Ausführung)" if ausfuehren else "Probelauf — es wird nichts geschrieben.")
    print(f"Quelle: {plan.quelle}")
    print(f"Ziel:   {plan.ziel}")
    print(f"Datenbank: {plan.quelle} -> {plan.ziel / DB_NAME} (Backup-API)")
    for ordner in plan.kopieren:
        print(f"Ordner: {ordner}/ wird kopiert")
    for ordner in plan.fehlen:
        print(f"Ordner: {ordner}/ fehlt in der Quelle, wird übersprungen")
    print(f"pdf_path umzuschreiben: {len(plan.umschreiben)}")
    for alt, neu in plan.umschreiben:
        print(f"  {alt} -> {neu}")
    for alt in plan.unveraendert:
        print(f"  unverändert (Datei nicht gefunden): {alt}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Übernimmt die bisherigen Daten in den Ordner einer Person.")
    parser.add_argument("--daten", required=True, type=Path, help="Datenordner (enthält ticketdepot.sqlite)")
    parser.add_argument("--nutzer", required=True, help="Nutzer-ID: 1 bis 64 Zeichen aus A-Z, a-z, 0-9, '_' und '-'")
    parser.add_argument("--ausfuehren", action="store_true", help="wirklich kopieren (ohne Flag nur Probelauf)")
    args = parser.parse_args(argv)
    try:
        nutzer = pruefe_id(args.nutzer)
        plan = plane(args.daten, nutzer)
        ausgeben(plan, args.ausfuehren)
        if not args.ausfuehren:
            print("Probelauf beendet. Mit --ausfuehren übernehmen.")
            return 0
        fuehre_aus(plan, args.daten)
        print("Fertig. Die Originale sind unverändert.")
        return 0
    except (Fehler, sqlite3.Error, OSError) as e:
        print(f"Fehler: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
