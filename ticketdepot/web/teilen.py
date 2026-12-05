"""POST /teilen: PDFs from a phone's share sheet, multipart/form-data, one or more in "pdf".

Needs no token (see sicherheit.py). Answers in plain text for a Shortcut to show; a
browser (Accept: text/html) is sent back to the list instead, with the result as a message.
"""

from __future__ import annotations

import base64
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from ..api import Api

SHARE_LIMIT = 40 * 1024 * 1024  # a few ticket PDFs at once; refuse anything bigger unread


def router(api: Api) -> APIRouter:
    r = APIRouter()

    @r.post("/teilen")
    async def teilen(request: Request):
        if int(request.headers.get("content-length") or 0) > SHARE_LIMIT:
            return PlainTextResponse("Request Entity Too Large", 413)
        if not request.headers.get("content-type", "").startswith("multipart/form-data"):
            return PlainTextResponse("Unsupported Media Type", 415)
        form = await request.form()
        messages = []
        for part in form.getlist("pdf"):
            if not isinstance(part, UploadFile):
                continue
            data = await part.read()
            name = part.filename or "ticket.pdf"
            result = await run_in_threadpool(api.import_pdf, name, base64.b64encode(data).decode())
            messages.append(result["message"])
        if not messages:
            messages = ["Keine PDF erhalten: Das Formularfeld muss „pdf“ heißen."]
        text = "\n".join(messages)
        if "text/html" in request.headers.get("accept", ""):
            return RedirectResponse(f"/?geteilt={quote(text)}", status_code=303)
        return PlainTextResponse(text)

    return r
