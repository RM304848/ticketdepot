"""Delays are fetched on the server, one journey after another (docs/neubau-plan.md, 5.3).

The old page fetched them from the browser and stopped when the window closed. Now a
thread takes journeys from a queue and calls Api.check (20 to 60 s each, network outside
the Api lock). It starts after the launch, after an import, from "Verspätung prüfen" on a
card, from "Alle prüfen", and when Offen opens and the last round is a while ago (a home
server runs for weeks).

The pages show a status line that asks every 3 s while the worker runs (pruefung.html).
Each finished round counts up `runde`; a page that saw an older round reloads.

Off (`an=False`) it accepts nothing: tests and the app without network stay offline.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable

WIEDER_NACH = 15 * 60  # s: Offen starts a new round at most this often


class Arbeiter:
    def __init__(self, pruefe: Callable[[int], object], *, an: bool):
        self._pruefe = pruefe
        self.an = an
        self._lock = threading.Lock()
        self._warte: list[int] = []
        self._aktuell: int | None = None
        self._thread: threading.Thread | None = None
        self._gesamt = self._fertig = self._fehler = 0
        self._begonnen: float | None = None  # None: no round yet (monotonic() can be small after a boot)
        self.runde = 0

    def anstossen(self, ids: Iterable[int]) -> None:
        if not self.an:
            return
        with self._lock:
            neu = [i for i in dict.fromkeys(ids) if i not in self._warte and i != self._aktuell]
            if not neu:
                return
            if self._thread is None:  # a new round
                self._gesamt = self._fertig = self._fehler = 0
                self._begonnen = time.monotonic()
                self._thread = threading.Thread(target=self._lauf, name="verspaetungen", daemon=True)
                self._thread.start()
            self._warte += neu
            self._gesamt += len(neu)

    def nachsehen(self, faellig: Callable[[], list[int]]) -> None:
        """Starts a round with `faellig()` unless one ran in the last WIEDER_NACH seconds."""
        with self._lock:
            ruhig = self._thread is None and (self._begonnen is None
                                              or time.monotonic() - self._begonnen > WIEDER_NACH)
        if self.an and ruhig:
            self.anstossen(faellig())

    def status(self) -> dict:
        with self._lock:
            return {"laeuft": self._thread is not None, "fertig": self._fertig, "gesamt": self._gesamt,
                    "fehler": self._fehler, "runde": self.runde}

    def warten(self, timeout: float = 5) -> bool:
        """For tests: blocks until the current round is done."""
        with self._lock:
            thread = self._thread
        if thread:
            thread.join(timeout)
        return not self.status()["laeuft"]

    def _lauf(self) -> None:
        while True:
            with self._lock:
                if not self._warte:
                    self._thread, self._aktuell = None, None
                    self.runde += 1
                    return
                self._aktuell = self._warte.pop(0)
            try:
                self._pruefe(self._aktuell)
            except Exception:  # a deleted journey, no network: the next one still runs
                with self._lock:
                    self._fehler += 1
            with self._lock:
                self._fertig += 1
