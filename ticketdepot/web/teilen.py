"""POST /teilen: PDFs from a phone's share sheet (Android, manifest `share_target`),
multipart/form-data, one or more in "pdf".

Needs no token (see sicherheit.py): the system sends none. A browser (Accept: text/html)
is sent to Offen, which shows the result; anything else gets it as plain text. The delays
of the new journeys are fetched right after (arbeiter.py).
"""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from .nutzer import Eintrag

SHARE_LIMIT = 40 * 1024 * 1024  # a few ticket PDFs at once; refuse anything bigger unread


def router(eintrag_fuer: Callable[[Request], Eintrag]) -> APIRouter:
    r = APIRouter()

    @r.post("/teilen")
    async def teilen(request: Request):
        if int(request.headers.get("content-length") or 0) > SHARE_LIMIT:
            return PlainTextResponse("Request Entity Too Large", 413)
        if not request.headers.get("content-type", "").startswith("multipart/form-data"):
            return PlainTextResponse("Unsupported Media Type", 415)
        e = eintrag_fuer(request)
        form = await request.form()
        messages = []
        for part in form.getlist("pdf"):
            if not isinstance(part, UploadFile):
                continue
            data = await part.read()
            name = part.filename or "ticket.pdf"
            result = await run_in_threadpool(e.api.import_bytes, name, data)
            messages.append(result["message"])
        if not messages:
            messages = ["Keine PDF erhalten: Das Formularfeld muss „pdf“ heißen."]
        else:
            e.arbeiter.anstossen(e.api.due_checks())
        text = "\n".join(messages)
        if "text/html" in request.headers.get("accept", ""):
            return RedirectResponse(f"/?geteilt={quote(text)}", status_code=303)
        return PlainTextResponse(text)

    return r
