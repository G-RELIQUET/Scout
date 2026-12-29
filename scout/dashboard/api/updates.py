"""Whether Scout looks for its own new versions."""

from fastapi import APIRouter

from scout.dashboard.api.tools import Unable, Using
from scout.dashboard.schemas import SwitchReceived, SwitchSent
from scout.store.updates import KEY

router = APIRouter()


@router.get("/updates")
def read(tools: Using) -> SwitchSent:
    """``enabled`` is None where there is nothing to choose: in the demonstration, and before the
    first ``scout run`` of this version."""
    state = None if tools.demo else tools.store.sources.get(KEY)
    return SwitchSent(enabled=state and state.enabled)


@router.put("/updates")
def change(tools: Using, wanted: SwitchReceived) -> SwitchSent:
    if tools.demo or not tools.store.sources.enable(KEY, wanted.enabled):
        raise Unable(409, "Rien à régler ici pour l'instant.")
    return SwitchSent(enabled=wanted.enabled)
