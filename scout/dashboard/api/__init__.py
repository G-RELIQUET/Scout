"""The local API: what the pages read and what the user asks. One module per subject.

Routes are plain functions, run in threads, but for the one that waits for Claude. They know
nothing of who is asking: ``scout.dashboard.auth`` stands before them.
"""

import logging
from collections.abc import Sequence

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from scout.core.errors import (
    CriteriaError,
    MailboxError,
    ScoutError,
    SortedAlreadyError,
    StoreError,
    ToFix,
)
from scout.dashboard.api import (
    agencies,
    autostart,
    captures,
    decisions,
    limits,
    listings,
    mailbox,
    map,
    notices,
    places,
    properties,
    searches,
    services,
    sources,
    status,
    updates,
)
from scout.dashboard.api.tools import Tools, Unable
from scout.dashboard.schemas import Problem

log = logging.getLogger(__name__)

_MISREAD = "Scout n'a pas compris cette demande. Rechargez la page, puis réessayez."
_CRASH = (
    "Scout a rencontré un problème inattendu. Réessayez. Si cela continue, le détail est"
    " dans son journal, dashboard.log."
)


def install(app: FastAPI, tools: Tools) -> None:
    """Every route under ``/api``, and one shape for whatever goes wrong: ``Problem``.

    The sentence of a ``ScoutError`` or of ``Unable`` is shown as it is. Any other error
    comes from a page that is out of date, or from a bug.
    """
    app.state.tools = tools
    homes = (listings, decisions, properties, searches, places, map)
    where_from = (sources, agencies, captures, mailbox, services)
    for module in (*homes, *where_from, status, limits, autostart, notices, updates):
        app.include_router(module.router, prefix="/api")
    app.add_exception_handler(ScoutError, _expected)
    app.add_exception_handler(HTTPException, _refused)
    app.add_exception_handler(RequestValidationError, _misread)
    app.add_exception_handler(Exception, _unexpected)


def _answer(code: int, message: str, problems: Sequence[ToFix] = ()) -> JSONResponse:
    return JSONResponse(Problem(message=message, problems=list(problems)).model_dump(), code)


async def _expected(request: Request, error: ScoutError) -> JSONResponse:
    if isinstance(error, CriteriaError):  # how much to fix, not what: see ``_misread``
        log.warning("%s: search refused, %d to fix", request.url.path, len(error.problems))
        return _answer(422, str(error), error.problems)
    if isinstance(error, SortedAlreadyError):  # an old page, and nothing went wrong
        return _answer(409, str(error))
    log.warning("%s: %s", type(error).__name__, error, exc_info=error.__cause__)
    if isinstance(error, MailboxError) and error.field:
        return _answer(400, str(error), [ToFix(error.field, str(error))])
    return _answer(503 if isinstance(error, StoreError) else 400, str(error))


async def _refused(request: Request, error: HTTPException) -> JSONResponse:
    return _answer(error.status_code, error.detail if isinstance(error, Unable) else _MISREAD)


async def _misread(request: Request, error: RequestValidationError) -> JSONResponse:
    # Where, not what: a search is the user's own business. And not all of it: what a stranger
    # sends would take the place of the lines that matter.
    where = [([str(name)[:40] for name in e["loc"][:6]], e["type"]) for e in error.errors()[:5]]
    log.warning("%s: %s", request.url.path, where)
    return _answer(422, _MISREAD)


async def _unexpected(request: Request, error: Exception) -> JSONResponse:
    log.error("%s %s", request.method, request.url.path, exc_info=error)
    return _answer(500, _CRASH)
