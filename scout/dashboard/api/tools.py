"""What the routes work with."""

from asyncio import Lock
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated

import httpx2
from fastapi import Depends, HTTPException, Path, Query, Request

from scout.brain.calls import Asks
from scout.core.autostart import Autostart
from scout.core.clock import Clock
from scout.core.geo import Towns
from scout.core.secrets import Vault
from scout.core.settings import Settings
from scout.core.state import LoopSnapshot, LoopStatus
from scout.store import Store


@dataclass(frozen=True, slots=True)
class LoopSeen:
    """Its lock never lies. What it last said of itself may no longer be true."""

    now: datetime
    runs: bool
    last: LoopSnapshot | None

    @property
    def news(self) -> LoopSnapshot | None:
        """What it said, as long as it holds."""
        return self.last if self.runs and self.last and self.last.is_alive(self.now) else None

    @property
    def is_silent(self) -> bool:
        """A goodbye is no silence: a new loop has just started, and has yet to speak."""
        said_goodbye = self.last is None or self.last.status is LoopStatus.STOPPED
        return self.runs and self.news is None and not said_goodbye

    @property
    def status(self) -> LoopStatus | None:
        if self.news:
            return self.news.status
        if self.runs:
            return LoopStatus.RUNNING
        return LoopStatus.STOPPED if self.last else None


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
    vault: Vault  # where the password of the mailbox goes, and is read again by the loop alone
    demo: Callable[[str], str] | None = None  # see ``serve``
    autostart: Autostart | None = None  # None: the computer stays as it is
    show: Callable[[str], None] | None = None  # words on the screen. None: nobody is told
    turn: Lock = field(default_factory=Lock)  # of what the user decides, one at a time

    def loop(self) -> LoopSeen:
        return LoopSeen(self.clock.now(), self.loop_is_running(), self.store.loop.read())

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


async def after_the_decisions(tools: Using) -> None:
    """Who decides and leaves at once is ahead of the database: their choice waits for the loop
    to stop writing. The next page waits too, or it would not know of it.
    """
    async with tools.turn:
        pass


_LARGEST = 2**63 - 1  # that SQLite holds. Beyond, the address is wrong: 422
Id = Annotated[int, Path(le=_LARGEST)]
Asked = Annotated[int, Query(le=_LARGEST)]
Chosen = Annotated[int | None, Query(le=_LARGEST)]
Offset = Annotated[int, Query(ge=0, le=_LARGEST)]
