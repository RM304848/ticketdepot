"""Tests für tools/nutzer_uebernehmen.py. Alles läuft in tmp_path; echte Daten werden nie angefasst."""

import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import nutzer_uebernehmen as nu  # noqa: E402


def _quelle(daten: Path) -> None:
    """Flacher Altbestand: Datenbank mit zwei Tickets (eines mit fehlender PDF), pdfs/ und evidence/."""
    daten.mkdir(parents=True)
    (daten / "pdfs").mkdir()
    (daten / "evidence").mkdir()
    (daten / "pdfs" / "a.pdf").write_bytes(b"%PDF-a")
    (daten / "pdfs" / "b.pdf").write_bytes(b"%PDF-b")
    (daten / "evidence" / "x.png").write_bytes(b"png")
    db = sqlite3.connect(daten / nu.DB_NAME)
    db.executescript(
        """CREATE TABLE tickets (order_number TEXT PRIMARY KEY, data TEXT NOT NULL, pdf_path TEXT, imported_at TEXT NOT NULL);
           INSERT INTO tickets VALUES ('1', '{}', '%s', '2026-01-01');
           INSERT INTO tickets VALUES ('2', '{}', '%s', '2026-01-01');
           INSERT INTO tickets VALUES ('3', '{}', NULL, '2026-01-01');"""
        % (daten / "pdfs" / "a.pdf", "/alt/fehlt/gone.pdf")
    )
    db.commit()
    db.close()


def _pfade(db_pfad: Path) -> dict[str, str | None]:
    with sqlite3.connect(db_pfad) as db:
        return dict(db.execute("SELECT order_number, pdf_path FROM tickets").fetchall())


def _snapshot(ordner: Path) -> dict[str, bytes]:
    return {str(p.relative_to(ordner)): p.read_bytes() for p in ordner.rglob("*") if p.is_file()}


def test_probelauf_schreibt_nichts(tmp_path, capsys):
    daten = tmp_path / "daten"
    _quelle(daten)
    vorher = _snapshot(daten)

    assert nu.main(["--daten", str(daten), "--nutzer", "rahul"]) == 0

    assert not (daten / "nutzer").exists()
    assert _snapshot(daten) == vorher
    out = capsys.readouterr().out
    assert "Probelauf" in out
    assert str(daten / "pdfs" / "a.pdf") in out


def test_ausfuehren_kopiert_und_schreibt_pfade_um(tmp_path):
    daten = tmp_path / "daten"
    _quelle(daten)
    vorher = _snapshot(daten)
    ziel = daten / "nutzer" / "rahul"

    assert nu.main(["--daten", str(daten), "--nutzer", "rahul", "--ausfuehren"]) == 0

    assert (ziel / nu.DB_NAME).is_file()
    assert (ziel / "pdfs" / "a.pdf").read_bytes() == b"%PDF-a"
    assert (ziel / "pdfs" / "b.pdf").read_bytes() == b"%PDF-b"
    assert (ziel / "evidence" / "x.png").read_bytes() == b"png"
    # Nur Ticket 1 hat eine vorhandene Datei; Ticket 2 zeigt auf fehlende Datei und bleibt wie es war.
    assert _pfade(ziel / nu.DB_NAME) == {
        "1": str(ziel / "pdfs" / "a.pdf"),
        "2": "/alt/fehlt/gone.pdf",
        "3": None,
    }
    # Originale: Bytes unverändert, Datenbank zeigt noch auf den alten Ort.
    alt_bestand = {k: v for k, v in _snapshot(daten).items() if not k.startswith("nutzer")}
    assert alt_bestand == vorher
    assert _pfade(daten / nu.DB_NAME)["1"] == str(daten / "pdfs" / "a.pdf")


def test_zweiter_lauf_bricht_ab_ohne_zu_ueberschreiben(tmp_path, capsys):
    daten = tmp_path / "daten"
    _quelle(daten)
    ziel = daten / "nutzer" / "rahul"
    assert nu.main(["--daten", str(daten), "--nutzer", "rahul", "--ausfuehren"]) == 0
    kopie = _snapshot(ziel)

    assert nu.main(["--daten", str(daten), "--nutzer", "rahul", "--ausfuehren"]) == 1

    assert _snapshot(ziel) == kopie
    assert "existiert schon" in capsys.readouterr().err


def test_fehlende_quelle_gibt_fehler(tmp_path, capsys):
    daten = tmp_path / "leer"
    daten.mkdir()

    assert nu.main(["--daten", str(daten), "--nutzer", "rahul", "--ausfuehren"]) == 1

    assert not (daten / "nutzer").exists()
    assert "Quell-Datenbank fehlt" in capsys.readouterr().err


@pytest.mark.parametrize("nutzer", ["../x", "", "a/b", "a" * 65, "a b", ".."])
def test_ungueltige_id_wird_abgelehnt(tmp_path, nutzer, capsys):
    daten = tmp_path / "daten"
    _quelle(daten)

    assert nu.main(["--daten", str(daten), "--nutzer", nutzer, "--ausfuehren"]) == 1

    assert not (daten / "nutzer").exists()
    assert not (tmp_path / "x").exists()
    assert "Ungültige Nutzer-ID" in capsys.readouterr().err


@pytest.mark.parametrize("nutzer", ["rahul", "R-2_b", "a" * 64])
def test_gueltige_id(nutzer):
    assert nu.pruefe_id(nutzer) == nutzer
