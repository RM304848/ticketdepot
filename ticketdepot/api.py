"""What the pages read and change (web/seiten.py, web/aktionen.py), plus the downloads
served by GET (original ticket, Nachweis-PDF, calendar files)."""

from __future__ import annotations

import base64
import os
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import pymupdf

from . import __version__, calendar_ics, proof_pdf, rules
from .delays import BERLIN, check_legs
from .store import Store, data_dir
from .ticket_pdf import TicketParseError, parse_ticket_pdf

CLAIM_URL = "https://www.bahn.de/buchung/meine-reisen"
FORM_URL = "https://www.bahn.de/service/informationen-buchung/fahrgastrechte"
EVIDENCE_MAX_BYTES = 20 * 1024 * 1024  # a phone photo; screenshots are far smaller
EVIDENCE_MAX_SIDE = 2400  # px; enough to read a screenshot, keeps the Nachweis-PDF small
FINAL_AFTER = timedelta(days=2)  # raw IRIS data can still be revised shortly after the trip
INPUT_STATES = ("ask", "needs_arrival", "choose")


def _now() -> datetime:
    return datetime.now(BERLIN).replace(tzinfo=None)


class Api:
    def __init__(self, store: Store | None = None, daten: Path | None = None):
        """`daten`: the data folder (ticketdepot.sqlite, pdfs/, evidence/). None: the shared data_dir()."""
        self.daten = daten or data_dir()
        self.daten.mkdir(parents=True, exist_ok=True)
        self._store = store or (Store(self.daten / "ticketdepot.sqlite") if daten else Store())
        self._lock = threading.Lock()
        self._pdf_dir = self.daten / "pdfs"
        self._pdf_dir.mkdir(exist_ok=True)
        self._evidence_dir = self.daten / "evidence"
        self._evidence_dir.mkdir(exist_ok=True)

    # --- reading -------------------------------------------------------------

    def ping(self) -> dict:
        return {"app": "ticketdepot", "version": __version__}

    def overview(self) -> dict:
        views = self._views(_now())
        return {"journeys": views, "summary": _summary(views), "config": rules.config() | {"version": __version__}}

    def journey(self, journey_id: int) -> dict:
        """One journey as in overview(). KeyError for an unknown id."""
        with self._lock:
            return self._view(self._store.journey(journey_id), _now())

    def due_checks(self) -> list[int]:
        """Journeys whose delays should be (re)fetched: arrived, and data not final yet."""
        now = _now()
        with self._lock:
            rows = self._store.journeys()
        return [r["id"] for r in rows if r["journey"].arrival + timedelta(minutes=30) < now and not _final(r)]

    # --- import ----------------------------------------------------------------

    def import_bytes(self, filename: str, data: bytes) -> dict:
        tmp = self._pdf_dir / f".upload-{os.getpid()}-{threading.get_ident()}.pdf"
        tmp.write_bytes(data)
        try:
            return self._import_file(tmp, display_name=filename)
        finally:
            tmp.unlink(missing_ok=True)

    def import_downloads(self) -> dict:
        # bahn.de names its downloads "Ticket_<Auftrag>_<Datum>__<Name>.pdf" or "DB_Ticket_<Auftrag>.pdf"
        return self.import_folder(str(Path.home() / "Downloads"), "Ticket_*.pdf", "DB_Ticket_*.pdf")

    def import_folder(self, folder: str, *patterns: str) -> dict:
        path = Path(folder)
        files = sorted({p for pattern in patterns or ("*.pdf",) for p in path.glob(pattern)})
        results = [self._import_file(p) for p in files]
        new = sum(1 for r in results if r.get("new"))
        errors = [r["message"] for r in results if not r["ok"]]
        return {
            "ok": not errors,
            "message": f"{len(results)} Ticket-PDFs in {path.name} gefunden, {new} neu importiert."
            + (f" Fehler: {'; '.join(errors)}" if errors else ""),
        }

    def _import_file(self, path: Path, display_name: str | None = None) -> dict:
        name = display_name or path.name
        try:
            ticket = parse_ticket_pdf(path)
        except (TicketParseError, RuntimeError, ValueError) as e:
            return {"ok": False, "message": f"{name}: {e}"}
        copy = self._pdf_dir / f"{ticket.order_number}.pdf"
        copy.write_bytes(path.read_bytes())
        with self._lock:
            new = self._store.save_ticket(ticket, str(copy))
        route = f"{ticket.journeys[0].origin} nach {ticket.journeys[0].destination}"
        verb = "importiert" if new else "aktualisiert"
        return {"ok": True, "new": new, "message": f"Auftrag {ticket.order_number} ({route}) {verb}."}

    # --- user input --------------------------------------------------------------

    def update(self, journey_id: int, fields: dict) -> dict:
        if "ridden" in fields:
            fields = {"choice": "", **fields}  # a new answer means a new choice
        with self._lock:
            self._store.update_journey(journey_id, fields)
            return self._view(self._store.journey(journey_id), _now())

    def mark_claimed(self, journey_id: int) -> dict:
        """The user confirmed in the claim dialog that the claim was sent."""
        return self.update(journey_id, {"claim_status": "beantragt", "claim_date": _now().date().isoformat()})

    def mark_used(self, journey_id: int) -> dict:
        return self.update(journey_id, {"vorrat_used_on": _now().date().isoformat()})

    def reset_answer(self, journey_id: int) -> dict:
        fields = {"ridden": "", "choice": "", "vorrat_used_on": None, "manual_arrival": None, "reported": ""}
        return self.update(journey_id, fields)

    def report(self, journey_id: int, what: str) -> dict:
        """The user's own statement: "anschluss" (connection missed), "ausfall" (train not in the data)
        or "zugbindung" (lifted by the forecast, even if the train made up the delay later)."""
        if what not in ("anschluss", "ausfall", "zugbindung", ""):
            raise ValueError(what)
        return self.update(journey_id, {"reported": what})

    def to_vorrat(self, journey_id: int) -> dict:
        """Not travelled, ticket kept for later. Where the data shows no lifted Zugbindung, the user states it."""
        with self._lock:
            lifted = self._view(self._store.journey(journey_id), _now())["verdict"]["zugbindung_aufgehoben"]
        fields = {"ridden": "nein", "choice": "vorrat", "vorrat_used_on": None}
        return self.update(journey_id, fields if lifted else {**fields, "reported": "zugbindung"})

    def add_evidence(self, journey_id: int, content_b64: str) -> dict:
        """The user's own proof that the Zugbindung was lifted (e.g. a screenshot of the DB message).
        Stored re-encoded as JPEG; it becomes a page of the Nachweis-PDF."""
        jpeg = _normalize_image(base64.b64decode(content_b64))
        with self._lock:
            self._store.journey(journey_id)  # KeyError for an unknown journey, before anything is written
            self._evidence_path(journey_id).write_bytes(jpeg)
            self._store.set_evidence(journey_id, _now().isoformat(timespec="seconds"))
            return self._view(self._store.journey(journey_id), _now())

    def remove_evidence(self, journey_id: int) -> dict:
        with self._lock:
            self._evidence_path(journey_id).unlink(missing_ok=True)
            self._store.set_evidence(journey_id, None)
            return self._view(self._store.journey(journey_id), _now())

    def delete_ticket(self, order_number: str) -> bool:
        with self._lock:
            for jid in self._store.journey_ids(order_number):
                self._evidence_path(jid).unlink(missing_ok=True)
            self._store.delete_ticket(order_number)
        return True

    def _evidence_path(self, journey_id: int) -> Path:
        return self._evidence_dir / f"{int(journey_id)}.jpg"

    # --- delays -------------------------------------------------------------------

    def check(self, journey_id: int) -> dict:
        with self._lock:
            row = self._store.journey(journey_id)
        delays = check_legs(row["journey"].legs, _now())  # network, outside the lock
        with self._lock:
            self._store.save_delays(journey_id, delays)
            return self._view(self._store.journey(journey_id), _now())

    # --- claim assistant ------------------------------------------------------------

    def claim_info(self, journey_id: int) -> dict:
        """Everything the DB claim form asks for, ready to copy."""
        with self._lock:
            row = self._store.journey(journey_id)
            view = self._view(row, _now())
        ticket, journey, v = row["ticket"], row["journey"], view["verdict"]
        dep, arr = journey.departure, journey.arrival
        trains = "; ".join(
            f"{leg.train} ({leg.origin} {leg.departure:%H:%M} → {leg.destination} {leg.arrival:%H:%M})" for leg in journey.legs
        )
        fields = [
            ("Auftragsnummer", ticket.order_number),
            ("Reisedatum", f"{dep:%d.%m.%Y}"),
            ("Startbahnhof", journey.origin),
            ("Zielbahnhof", journey.destination),
            ("Geplante Abfahrt", f"{dep:%H:%M}"),
            ("Geplante Ankunft", f"{arr:%d.%m.%Y %H:%M}"),
            ("Gebuchte Züge", trains),
        ]
        reason = v["disruption"] or "Verspätung"
        if v["claim_kind"] == "entschaedigung":
            actual = row["manual_arrival"] or (row["delays"][-1].arr_actual if row["delays"] else None)
            fields += [
                ("Tatsächliche Ankunft am Ziel", f"{datetime.fromisoformat(actual):%d.%m.%Y %H:%M}" if actual else "–"),
                ("Verspätung am Ziel", f"{v['delay_min']} min"),
                ("Anlass", reason),
                ("Anspruch", f"{v['pct']} % Entschädigung: {rules._eur(v['amount_eur'])}"),
            ]
        elif v["claim_kind"] == "erstattung":
            expected = f"{v['delay_min']} min" if v["delay_min"] is not None else reason
            fields += [
                ("Anlass", f"Fahrt nicht angetreten wegen {reason} (erwartet: {expected})"),
                ("Anspruch", f"Erstattung des Fahrpreises: {rules._eur(v['amount_eur'])}"),
            ]
        price = rules._eur(ticket.price_eur)
        if len(ticket.journeys) > 1:
            price += f" (Hin- und Rückfahrt, Basis {rules._eur(view['price_basis'])})"
        fields.append(("Fahrpreis", price))
        return {
            "title": f"{journey.origin} → {journey.destination}, {dep:%d.%m.%Y}",
            "headline": v["headline"],
            "kind": v["claim_kind"],
            "fields": [{"label": k, "value": val} for k, val in fields],
            "all_text": "\n".join(f"{k}: {val}" for k, val in fields),
            "order_number": ticket.order_number,
            "claim_url": CLAIM_URL,
            "form_url": FORM_URL,
        }

    # --- downloads (GET, see web/downloads.py) ---------------------------------------

    def evidence_image(self, journey_id: int) -> bytes | None:
        path = self._evidence_path(journey_id)
        return path.read_bytes() if path.exists() else None

    def ticket_pdf(self, order_number: str) -> Path | None:
        with self._lock:
            rows = [r for r in self._store.journeys() if r["order_number"] == order_number]
        path = Path(rows[0]["pdf_path"]) if rows and rows[0]["pdf_path"] else None
        return path if path and path.exists() else None

    def proof(self, journey_id: int) -> tuple[str, bytes] | None:
        with self._lock:
            row = self._store.journey(journey_id)
            view = self._view(row, _now())
        if not view["verdict"]["reuse_until"] or not row["pdf_path"] or not Path(row["pdf_path"]).exists():
            return None
        return proof_pdf.filename(view), proof_pdf.build(Path(row["pdf_path"]), view, self.evidence_image(journey_id))

    def calendar(self, journey_id: int | None = None) -> tuple[str, bytes] | None:
        """One journey's reminder, or (journey_id None) all open deadlines in one file."""
        if journey_id is None:
            events = [e for v in self._views(_now()) if (e := calendar_ics.event(v))]
            events.sort(key=lambda e: e["date"])
            return f"Ticketdepot_Fristen_{date.today():%Y-%m-%d}.ics", calendar_ics.ics(events)
        with self._lock:
            view = self._view(self._store.journey(journey_id), _now())
        e = calendar_ics.event(view)
        return (calendar_ics.filename(e), calendar_ics.ics([e])) if e else None

    def calendar_abo(self) -> bytes:
        """The subscription (web/kalenderabo.py): the deadlines of calendar() for all journeys,
        without order numbers or proof names. No deadlines is an empty, valid calendar."""
        events = [e for v in self._views(_now()) if (e := calendar_ics.event(v, abo=True))]
        events.sort(key=lambda e: e["date"])
        return calendar_ics.ics(events)

    # --- view model ----------------------------------------------------------------

    def _views(self, now: datetime) -> list[dict]:
        with self._lock:
            rows = self._store.journeys()
        return sorted((self._view(r, now) for r in rows), key=lambda v: v["departure"], reverse=True)

    def _view(self, row: dict, now: datetime) -> dict:
        ticket, journey, delays = row["ticket"], row["journey"], row["delays"]
        manual = datetime.fromisoformat(row["manual_arrival"]) if row["manual_arrival"] else None
        verdict = rules.evaluate(
            journey,
            ticket.price_basis_per_journey,
            delays,
            ridden=row["ridden"],
            choice=row["choice"],
            vorrat_used_on=row["vorrat_used_on"],
            controlled=row["controlled"],
            claim_status=row["claim_status"],
            manual_arrival=manual,
            now=now,
            reported=row["reported"],
        )
        view = {
            "id": row["id"],
            "idx": row["idx"],
            "order_number": ticket.order_number,
            "label": journey.label,
            "fare": ticket.fare,
            "trip_kind": ticket.trip_kind,
            "travel_class": ticket.travel_class,
            "price": ticket.price_eur,
            "price_basis": ticket.price_basis_per_journey,
            "origin": journey.origin,
            "destination": journey.destination,
            "departure": journey.departure.isoformat(),
            "arrival": journey.arrival.isoformat(),
            "zugbindung": ticket.zugbindung,
            "legs": [
                {**leg.to_dict(), "delay": delays[i].to_dict() | {"delay_min": delays[i].arrival_delay_min} if delays else None}
                for i, leg in enumerate(journey.legs)
            ],
            "has_pdf": bool(row["pdf_path"]),
            "delays_checked": row["delays_checked"],
            "delays_final": _final(row),
            **{k: row[k] for k in ("ridden", "choice", "vorrat_used_on", "reported", "controlled", "claim_status", "claim_date", "claim_amount", "manual_arrival", "notes", "evidence_added")},
            "verdict": verdict.to_dict(),
        }
        if verdict.state in ("claim", "reuse"):
            e = calendar_ics.event(view)
            view["google_calendar_url"] = calendar_ics.google_url(e) if e else None
        if verdict.reuse_until:
            view["proof_filename"] = proof_pdf.filename(view)
        return view


def _normalize_image(data: bytes) -> bytes:
    """Any image MuPDF can read → upright RGB JPEG, at most EVIDENCE_MAX_SIDE px on the long side.
    Rendered via a document page: unlike a plain Pixmap, that applies the EXIF rotation of phone photos."""
    if len(data) > EVIDENCE_MAX_BYTES:
        raise ValueError(f"Bild zu groß (höchstens {EVIDENCE_MAX_BYTES // 1024 // 1024} MB).")
    try:
        pixels = pymupdf.Pixmap(data)
        with pymupdf.open(stream=data, filetype=_image_type(data)) as doc:
            page = doc[0]
            scale = min(max(pixels.width, pixels.height), EVIDENCE_MAX_SIDE) / max(page.rect.width, page.rect.height)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    except Exception:
        raise ValueError("Das Bild konnte nicht gelesen werden. Bitte als PNG oder JPEG hochladen (z. B. ein Screenshot).") from None
    return pix.tobytes("jpeg", jpg_quality=85)


def _image_type(data: bytes) -> str:
    return "png" if data.startswith(b"\x89PNG") else "jpg" if data.startswith(b"\xff\xd8") else "image"


def _final(row: dict) -> bool:
    delays = row["delays"]
    if not delays or any(d.status == "pending" for d in delays):
        return False
    if all(d.source == "monthly" for d in delays):
        return True
    return _now() - row["journey"].arrival > FINAL_AFTER


def offen_zeile(summe: dict) -> str | None:
    """The one line above Offen (and under the tile on the Launchpad) from a summary. None:
    nothing is open."""
    teile = []
    if n := summe["open_count"]:
        teile.append(f"{n} {'Antrag' if n == 1 else 'Anträge'} bereit, {rules._eur(summe['open_eur'])}")
    if n := summe["needs_input"]:
        teile.append(f"{n} {'Frage' if n == 1 else 'Fragen'}")
    if n := summe["due_soon"]:
        teile.append(f"{n} bald fällig")
    return " · ".join(teile) or None


def _summary(views: list[dict]) -> dict:
    open_claims = [v for v in views if v["verdict"]["state"] == "claim"]
    return {
        "count": len(views),
        "open_eur": round(sum(v["verdict"]["amount_eur"] or 0 for v in open_claims), 2),
        "open_count": len(open_claims),
        "needs_input": sum(1 for v in views if v["verdict"]["state"] in INPUT_STATES),
        "due_soon": sum(1 for v in views if v["verdict"]["due_soon"]),
    }
