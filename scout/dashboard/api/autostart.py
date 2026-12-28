"""Whether Scout starts with the computer."""

from fastapi import APIRouter

from scout.dashboard.api.tools import Unable, Using
from scout.dashboard.schemas import SwitchReceived, SwitchSent

router = APIRouter()


@router.get("/autostart")
def read(tools: Using) -> SwitchSent:
    """``enabled`` is None where there is nothing to choose: in the demonstration."""
    return SwitchSent(enabled=tools.autostart and tools.autostart.is_on())


@router.put("/autostart")
def change(tools: Using, wanted: SwitchReceived) -> SwitchSent:
    """From the next session on: a Scout that runs goes on."""
    if tools.autostart is None:
        raise Unable(409, "La démonstration ne change rien à votre ordinateur.")
    if wanted.enabled:
        tools.autostart.turn_on()
    else:
        tools.autostart.turn_off()
    return SwitchSent(enabled=wanted.enabled)
