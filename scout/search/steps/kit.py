"""What the steps work with, and how they work without holding the loop up."""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import ParamSpec, Protocol, TypeVar

from scout.core.clock import Clock
from scout.core.criteria import Search
from scout.core.errors import SiteUnreachableError
from scout.core.geo import Towns
from scout.core.listing import Listing
from scout.core.pairs import Comparison
from scout.core.public import Known
from scout.core.state import SourceInfo
from scout.core.verdict import Verdict
from scout.search.sources.base import Fetch, Source, Target
from scout.search.sources.city_page import TownSource
from scout.store import Store

log = logging.getLogger(__name__)

P = ParamSpec("P")
T = TypeVar("T")

DAY = timedelta(days=1)

Judge = Callable[[Search, Listing, Towns, datetime, Known], Verdict]
Compare = Callable[[Listing, Listing], Comparison]


class Doors(Protocol):
    """What the steps need of ``scout.search.fetch.Web``."""

    def site(self, info: SourceInfo) -> Fetch: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class Kit:
    """What every step works with."""

    store: Store
    towns: Towns
    clock: Clock
    judge: Judge  # ``scout.search.rules.judge``
    compare: Compare  # ``scout.search.group.compare``


@dataclass(slots=True, kw_only=True)
class Visit:
    """One site during one pass: what to work with, then what came out of it."""

    kit: Kit
    source: Source | TownSource
    fetch: Fetch
    target: Target
    began: datetime
    answered: bool = False  # it gave its list
    found: int = 0  # listings of this list that the searches look at
    new: int = 0  # those put online since the last pass
    opened: int = 0  # pages it sent
    joined: int = 0  # among these, listings of a home that Scout already had
    unreadable: int = 0  # the last ones in a row that show no listing, whatever the pass
    puzzled: bool = False  # among those, one that Scout can't read. The others are gone
    works: bool = False  # one page at least showed its listing
    gone: list[Listing] = field(default_factory=list)  # led nowhere, since that page
    silence: tuple[Listing, SiteUnreachableError] | None = None  # in place of the last page
    problem: str | None = None  # French: why the turn could not be finished

    @property
    def key(self) -> str:
        return self.source.info.key


async def aside(work: Callable[P, T], *arguments: P.args, **options: P.kwargs) -> T:
    """Do blocking work in a thread, so that the loop goes on beating.

    Once begun, it goes to its end, and a pass that is cut waits for it: what a site has
    sent is always saved, and nothing is still being written when the next pass starts.
    To be given in pieces of a fraction of a second.
    """
    running = asyncio.create_task(asyncio.to_thread(work, *arguments, **options))
    try:
        return await asyncio.shield(running)
    except asyncio.CancelledError:
        await asyncio.wait({running})
        if error := running.exception():
            log.error("a failure while the pass was being cut", exc_info=error)
        raise
