"""One Api (and one Arbeiter) per signed-in person, each with its own data folder.

`basis/nutzer/<user_id>/` holds that person's ticketdepot.sqlite, pdfs/ and evidence/.
`user_id` is Identity.user_id from zugang. The check on the id comes before anything is
created, and the resolved folder must stay inside `basis/nutzer` (no symlink escape).
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from pathlib import Path

from ..api import Api
from .arbeiter import Arbeiter

_ERLAUBT = re.compile(r"[A-Za-z0-9_-]{1,64}")


@dataclass(frozen=True)
class Eintrag:
    api: Api
    arbeiter: Arbeiter


class Nutzer:
    def __init__(self, basis: Path, *, verspaetungen: bool = False):
        self.basis = Path(basis)
        self._verspaetungen = verspaetungen
        self._lock = threading.Lock()
        self._eintraege: dict[str, Eintrag] = {}

    def fuer(self, user_id: str) -> Eintrag:
        """The entry for this person. The first call creates their folder and Api."""
        ordner = self._ordner(user_id)
        with self._lock:
            eintrag = self._eintraege.get(user_id)
            if eintrag is None:
                api = Api(daten=ordner)
                eintrag = Eintrag(api=api, arbeiter=Arbeiter(api.check, an=self._verspaetungen))
                self._eintraege[user_id] = eintrag
            return eintrag

    def ordner_bestehend(self, user_id: str) -> Path | None:
        """The folder of a person who has one already. Creates nothing: None for an id that is
        no folder name, for a folder that does not exist, and for one outside basis/nutzer."""
        try:
            ordner = self._ordner(user_id)
        except ValueError:
            return None
        return ordner if ordner.is_dir() else None

    def ordner_alle(self) -> list[Path]:
        """Every person's folder there is. Creates and opens nothing."""
        wurzel = self.basis / "nutzer"
        if not wurzel.is_dir():
            return []
        return [o for name in sorted(p.name for p in wurzel.iterdir()) if (o := self.ordner_bestehend(name))]

    def alle(self) -> list[Eintrag]:
        """Every entry opened so far."""
        with self._lock:
            return list(self._eintraege.values())

    def vorhandene_oeffnen(self) -> list[Eintrag]:
        """Opens every folder under basis/nutzer that already holds a ticketdepot.sqlite."""
        wurzel = self.basis / "nutzer"
        if not wurzel.is_dir():
            return []
        eintraege = []
        for ordner in sorted(wurzel.iterdir()):
            if not (ordner / "ticketdepot.sqlite").is_file():
                continue
            try:
                eintraege.append(self.fuer(ordner.name))
            except ValueError:  # a folder name that is no user id, or a symlink out of basis/nutzer
                continue
        return eintraege

    def _ordner(self, user_id: str) -> Path:
        if not isinstance(user_id, str) or not _ERLAUBT.fullmatch(user_id):
            raise ValueError(f"ungültige Nutzer-ID: {user_id!r}")
        wurzel = (self.basis / "nutzer").resolve()
        ordner = (wurzel / user_id).resolve()
        if not ordner.is_relative_to(wurzel) or ordner == wurzel:
            raise ValueError(f"Nutzer-Ordner liegt außerhalb von {wurzel}: {user_id!r}")
        return self.basis / "nutzer" / user_id
