"""The sites that Scout reads."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, Query

from scout.core.listing import LABELS, Kind
from scout.core.state import ControlKind, Request, RequestPurpose, SourceState
from scout.dashboard.api.status import settings_in_use
from scout.dashboard.api.tools import Tools, Unable, Using
from scout.dashboard.schemas import RequestSent, SourceReceived, SourceSent

router = APIRouter()
_PURPOSES = {
    RequestPurpose.ROBOTS: "règles du site",
    RequestPurpose.LIST: "liste des annonces",
    RequestPurpose.PAGE: "page d'une annonce",
}


@router.get("/sources")
def sources(tools: Using) -> list[SourceSent]:
    """In the order of their names. Empty before the first ``scout run``."""
    return _sent(tools, tools.store.sources.all())


@router.put("/sources/{key}")
def change(tools: Using, key: str, wanted: SourceReceived) -> SourceSent:
    """Turned on again, a site is looked at soon: a pass is asked for. 404 when unknown."""
    before = _find(tools, key)
    tools.store.sources.enable(key, wanted.enabled)
    if wanted.enabled and not before.enabled:
        tools.store.controls.ask(ControlKind.RUN_NOW, tools.clock.now())
    (after,) = _sent(tools, [replace(before, enabled=wanted.enabled)])
    return after


@router.get("/sources/{key}/requests")
def requests(
    tools: Using, key: str, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[RequestSent]:
    """The last things that Scout asked this site. 404 when unknown."""
    _find(tools, key)
    return [_line(request) for request in tools.store.requests.latest(limit, key)]


def _find(tools: Tools, key: str) -> SourceState:
    state = tools.store.sources.get(key)
    if state is None:
        raise Unable(
            404, "Scout ne connaît pas ce site. Rechargez la page pour voir ceux qu'il lit."
        )
    return state


def _sent(tools: Tools, states: Sequence[SourceState]) -> list[SourceSent]:
    store, now = tools.store, tools.clock.now()
    online = store.listings.online_by_source()
    limit = settings_in_use(tools, store.loop.read()).search.max_pages_per_source_per_day
    return [
        SourceSent(
            key=state.info.key,
            label=state.info.label,
            home=state.info.home,
            kinds=[LABELS[kind] for kind in Kind if kind in state.info.kinds],
            enabled=state.enabled,
            status=state.status,
            problem=state.problem,
            paused_until=state.paused_until,
            tried_at=state.tried_at,
            surveyed_at=state.surveyed_at,
            listed=state.listed,
            unplaced=state.unplaced,
            online=online.get(state.info.key, 0),
            pages_today=store.requests.pages_in_a_day(state.info.key, now),
            pages_limit=limit,
        )
        for state in states
    ]


def _line(request: Request) -> RequestSent:
    took = None if request.ended_at is None else request.ended_at - request.sent_at
    return RequestSent(
        sent_at=request.sent_at,
        purpose=request.purpose,
        purpose_label=_PURPOSES[request.purpose],
        url=request.url,
        status=request.status,
        seconds=None if took is None else took.total_seconds(),
    )
