"""The public services that Scout asks, and what each of them sees."""

from fastapi import APIRouter

from scout.core.public import Service
from scout.core.state import SourceState
from scout.dashboard.api import wording
from scout.dashboard.api.tools import Unable, Using
from scout.dashboard.schemas import ServiceSent, SourceReceived

router = APIRouter()


@router.get("/services")
def services(tools: Using) -> list[ServiceSent]:
    """Always in the same order. Empty before the first ``scout run`` of this version."""
    states = tools.store.sources.services()
    return [_sent(one, states[one]) for one in Service if one in states]


@router.put("/services/{service}")
def change(tools: Using, service: Service, wanted: SourceReceived) -> ServiceSent:
    """Turned off, it is asked nothing more, and what it said stays. Turned on again, the loop
    sees by itself what there is to ask. 404 before the first ``scout run`` of this version."""
    if not tools.store.sources.enable(service, wanted.enabled):
        raise Unable(404, "Scout n'a pas encore été relancé depuis sa mise à jour. Relancez-le.")
    return _sent(service, tools.store.sources.services()[service])


def _sent(service: Service, state: SourceState) -> ServiceSent:
    name, use, sees = wording.SERVICES[service]
    return ServiceSent(
        key=service,
        name=name,
        use=use,
        sees=sees,
        enabled=state.enabled,
        status=state.status,
        problem=state.problem,
        paused_until=state.paused_until,
        tried_at=state.tried_at,
    )
