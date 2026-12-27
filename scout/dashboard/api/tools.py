"""What the routes work with."""

from asyncio import Lock
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Annotated

import httpx2
from fastapi import Depends, HTTPException, Path, Query, Request

from scout.brain.calls import Asks
from scout.core.clock import Clock
from scout.core.geo import Towns
from scout.core.settings import Settings
from scout.store import Store


@dataclass(frozen=True, slots=True, kw_only=True)
class Tools:
    """One object for the whole life of the server, shared by its threads."""

    store: Store
    clock: Clock
    towns: Towns
    settings: Settings  # of ``scout.yaml``. The loop may follow others: see its snapshot
    loop_is_running: Callable[[], bool]
    web: httpx2.Client  # for one public service, the addresses of the IGN, and nothing else
    brain: Asks  # to turn a sentence into a search. The loop has its own
    demo: Callable[[str], str] | None = None  # see ``serve``
    turn: Lock = field(default_factory=Lock)  # of what the user decides, one at a time

    def photo(self, address: str) -> str:
        """Where the page finds a photo: at its site, or in the drawings of the demonstration."""
        return self.demo(address) if self.demo else address


class Unable(HTTPException):
    """``raise Unable(404, "Ce bien n'existe plus.")``: a French sentence, shown as it is."""


async def _tools(request: Request) -> Tools:
    return request.app.state.tools


Using = Annotated[Tools, Depends(_tools)]
"""``def inbox(tools: Using, …)`` in a route."""


async def in_turn(tools: Using) -> AsyncIterator[None]:
    """What the user decides, in the order that it comes. Side by side, waiting for the loop to
    stop writing, the last wish could be written first, and the one before would win.
    """
    async with tools.turn:
        yield


_LARGEST = 2**63 - 1  # that SQLite holds. Beyond, the address is wrong: 422
Id = Annotated[int, Path(le=_LARGEST)]
Chosen = Annotated[int | None, Query(le=_LARGEST)]
Offset = Annotated[int, Query(ge=0, le=_LARGEST)]
