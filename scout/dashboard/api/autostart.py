"""Whether Scout starts with the computer."""

from fastapi import APIRouter

from scout.dashboard.api.tools import Unable, Using
from scout.dashboard.schemas import AutostartReceived, AutostartSent

router = APIRouter()


@router.get("/autostart")
def read(tools: Using) -> AutostartSent:
    """``enabled`` is None where there is nothing to choose: in the demonstration."""
    return AutostartSent(enabled=tools.autostart and tools.autostart.is_on())


@router.put("/autostart")
def change(tools: Using, wanted: AutostartReceived) -> AutostartSent:
    """From the next session on: a Scout that runs goes on."""
    if tools.autostart is None:
        raise Unable(409, "La démonstration ne change rien à votre ordinateur.")
    if wanted.enabled:
        tools.autostart.turn_on()
    else:
        tools.autostart.turn_off()
    return AutostartSent(enabled=wanted.enabled)
