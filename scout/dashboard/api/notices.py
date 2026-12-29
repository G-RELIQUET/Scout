"""Whether Scout tells the user, on the screen of their computer, what is worth a look."""

import sys

from fastapi import APIRouter

from scout.dashboard.api.tools import Unable, Using
from scout.dashboard.schemas import NoticesSent, SwitchReceived
from scout.notify import HELP

router = APIRouter()


@router.get("/notices")
def read(tools: Using) -> NoticesSent:
    """``enabled`` is None where there is nothing to choose: in the demonstration."""
    wanted = tools.store.notices.wanted_since() is not None
    return NoticesSent(enabled=None if tools.show is None else wanted)


@router.put("/notices")
def change(tools: Using, wanted: SwitchReceived) -> NoticesSent:
    """Turned on, a first notice shows what they look like. Refused by the computer, they stay
    off, and the sentence says why."""
    if tools.show is None:
        raise Unable(409, "La démonstration n'affiche pas de notification.")
    if wanted.enabled:
        tools.show("Scout vous préviendra ici.")
    tools.store.notices.enable(wanted.enabled, tools.clock.now())
    trial = f"Un essai vient de partir. {HELP.get(sys.platform, '')}".strip()
    return NoticesSent(enabled=wanted.enabled, told=trial if wanted.enabled else None)
