"""Downloads served by GET: original ticket, Nachweis-PDF, evidence image, calendar files.

The paths are the same as before the rebuild, so saved links and calendar entries keep
pointing at the right thing."""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

from .nutzer import Eintrag


def router(eintrag_fuer: Callable[[Request], Eintrag]) -> APIRouter:
    r = APIRouter()

    @r.get("/ticket/{order_number}.pdf")
    def ticket(request: Request, order_number: str):
        api = eintrag_fuer(request).api
        pdf = api.ticket_pdf(order_number) if order_number.isdigit() else None
        return Response(pdf.read_bytes(), media_type="application/pdf") if pdf else _not_found()

    @r.get("/proof/{journey_id:int}.pdf")
    def proof(request: Request, journey_id: int):
        return _download(_safe(eintrag_fuer(request).api.proof, journey_id), "application/pdf")

    @r.get("/evidence/{journey_id:int}.jpg")
    def evidence(request: Request, journey_id: int):
        image = eintrag_fuer(request).api.evidence_image(journey_id)
        return Response(image, media_type="image/jpeg") if image else _not_found()

    @r.get("/ics/alle.ics")
    def calendar_all(request: Request):
        return _download(eintrag_fuer(request).api.calendar(), "text/calendar; charset=utf-8")

    @r.get("/ics/{journey_id:int}.ics")
    def calendar_one(request: Request, journey_id: int):
        return _download(_safe(eintrag_fuer(request).api.calendar, journey_id), "text/calendar; charset=utf-8")

    return r


def _download(result: tuple[str, bytes] | None, content_type: str) -> Response:
    if not result:
        return _not_found()
    name, body = result
    ascii_name = name.encode("ascii", "replace").decode()
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
    return Response(body, media_type=content_type, headers={"Content-Disposition": disposition})


def _not_found() -> Response:
    return PlainTextResponse("Not Found", 404)


def _safe(fn, *args):
    try:
        return fn(*args)
    except KeyError:
        return None
