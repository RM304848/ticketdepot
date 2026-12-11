from pathlib import Path
import threading

import pytest

from ticketdepot.web import nutzer as nutzer_module
from ticketdepot.web.nutzer import Nutzer

TESTDATEN = Path(__file__).parent.parent / "testdaten"
ICE_619 = TESTDATEN / "Ticket_900000000808_14.08.2026__TEST_08_hin_und_rueck.pdf"


@pytest.fixture
def basis(tmp_path):
    return tmp_path / "basis"


def test_two_ids_get_their_own_api_folder_and_arbeiter(basis):
    n = Nutzer(basis)
    a, b = n.fuer("abc"), n.fuer("def")
    assert a.api is not b.api
    assert a.arbeiter is not b.arbeiter
    assert a.api.daten == basis / "nutzer" / "abc"
    assert b.api.daten == basis / "nutzer" / "def"
    assert (basis / "nutzer" / "abc" / "ticketdepot.sqlite").is_file()
    assert (basis / "nutzer" / "def" / "ticketdepot.sqlite").is_file()


def test_same_id_gives_the_same_object(basis):
    n = Nutzer(basis)
    assert n.fuer("abc") is n.fuer("abc")
    assert [e.api.daten.name for e in n.alle()] == ["abc"]


def test_verspaetungen_off_by_default_and_in_arbeiter(basis):
    assert not Nutzer(basis).fuer("abc").arbeiter.an
    assert Nutzer(basis, verspaetungen=True).fuer("abc").arbeiter.an


@pytest.mark.parametrize("user_id", ["", "../x", "a/b", "a" * 65, ".", ".."])
def test_invalid_id_raises_and_creates_nothing(basis, user_id):
    n = Nutzer(basis)
    with pytest.raises(ValueError):
        n.fuer(user_id)
    assert not basis.exists()
    assert n.alle() == []


def test_symlink_out_of_nutzer_folder_is_refused(basis, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (basis / "nutzer").mkdir(parents=True)
    (basis / "nutzer" / "evil").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        Nutzer(basis).fuer("evil")
    assert list(outside.iterdir()) == []


def test_vorhandene_oeffnen_finds_existing_folders_and_skips_the_rest(basis):
    Nutzer(basis).fuer("alt")  # creates basis/nutzer/alt/ticketdepot.sqlite
    (basis / "nutzer" / "leer").mkdir(parents=True)  # no sqlite: ignored

    frisch = Nutzer(basis)
    offen = frisch.vorhandene_oeffnen()
    assert [e.api.daten.name for e in offen] == ["alt"]
    assert [e.api.daten.name for e in frisch.alle()] == ["alt"]
    assert not (basis / "nutzer" / "leer" / "pdfs").exists()


def test_vorhandene_oeffnen_without_any_folder(basis):
    assert Nutzer(basis).vorhandene_oeffnen() == []


def test_concurrent_fuer_creates_one_api(basis, monkeypatch):
    created = []
    original = nutzer_module.Api

    def counting(**kwargs):
        created.append(kwargs)
        return original(**kwargs)

    monkeypatch.setattr(nutzer_module, "Api", counting)
    n = Nutzer(basis)
    start = threading.Barrier(16)
    results = []

    def worker():
        start.wait()
        results.append(n.fuer("abc"))

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 16
    assert all(r is results[0] for r in results)
    assert len(created) == 1


def test_tickets_stay_in_their_own_api(basis):
    n = Nutzer(basis)
    a, b = n.fuer("abc"), n.fuer("def")
    assert a.api.import_bytes(ICE_619.name, ICE_619.read_bytes())["ok"]
    assert len(a.api.overview()["journeys"]) == 2  # Hin- und Rückfahrt from one ticket
    assert b.api.overview()["journeys"] == []
