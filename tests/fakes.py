"""Stand-ins shared by several tests."""

import asyncio
import heapq
import itertools
from datetime import UTC, datetime, timedelta
from typing import Any

from scout.core.criteria import Between, Commune, Communes, Criterion, Level, OneOf, Search
from scout.core.listing import Channel, Fact, Listing, Origin

START = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
NANTES = Commune("44109", "Nantes", "44000")


def a_search(*criteria: Criterion, **options: Any) -> Search:
    """A house in Nantes, 350 000 € at most, plus these criteria. Same key: it replaces."""
    basis = (
        Criterion("kind", Level.REQUIRED, OneOf(frozenset({"house"}))),
        Criterion("cities", Level.REQUIRED, Communes((NANTES,))),
        Criterion("price", Level.REQUIRED, Between(maximum=350_000)),
    )
    keys = {criterion.key for criterion in criteria}
    kept = tuple(criterion for criterion in basis if criterion.key not in keys)
    return Search(**{"name": "Recherche inventée", "criteria": (*kept, *criteria)} | options)


def a_listing(*texts: Fact, options: dict[str, Any] | None = None, **fields: Any) -> Listing:
    """An invented house in Nantes whose page was opened, with these facts.

    ``fields`` are the facts of its fields, None to remove one of the basis. ``texts``
    are read in its description. ``options`` go to ``Listing``.
    """
    basis = {"kind": "house", "city": "Nantes", "postcode": "44000", "insee": "44109"}
    values = {name: value for name, value in (basis | fields).items() if value is not None}
    return Listing(
        **{
            "source": "exemple",
            "external_id": "A1",
            "channel": Channel.SITE,
            "url": "https://agence.example/annonces/A1",
            "title": "Maison inventée",
            "description": "Maison de ville avec jardin.",
            "facts": (*(Fact(k, v, Origin.FIELD) for k, v in values.items()), *texts),
            "id": 1,
            "property_id": 1,
            "first_seen_at": START,
            "last_seen_at": START,
            "opened_at": START,
        }
        | (options or {})
    )


class FakeClock:
    """Time that moves only when the test says so. A day passes in no time.

    Works for code whose every wait goes through ``Clock.sleep``.
    """

    def __init__(self, start: datetime = START) -> None:
        self._now = start
        self._waiting: list[tuple[datetime, int, asyncio.Future[None]]] = []
        self._order = itertools.count()

    def now(self) -> datetime:
        return self._now

    async def sleep(self, seconds: float) -> None:
        wake = asyncio.get_running_loop().create_future()
        until = self._now + timedelta(seconds=max(seconds, 0))
        heapq.heappush(self._waiting, (until, next(self._order), wake))
        await wake

    async def advance(self, length: timedelta = timedelta()) -> None:
        """Let time pass, waking each sleeper at its own moment."""
        end = self._now + length
        await _settle()
        while self._waiting and self._waiting[0][0] <= end:
            moment, _, wake = heapq.heappop(self._waiting)
            self._now = max(self._now, moment)
            if not wake.done():
                wake.set_result(None)
                await _settle()
        self._now = max(self._now, end)

    def computer_sleeps(self, length: timedelta) -> None:
        """Time moves on while nobody is awake to see it. Follow with ``advance``."""
        self._now += length


async def _settle() -> None:
    """Let every coroutine that can move go as far as it can.

    Code that never rests would burn the user's processor: the test fails.
    """
    ready = asyncio.get_running_loop()._ready  # private, but nothing else tells
    for _ in range(500):
        await asyncio.sleep(0)
        if not ready:
            return
    raise AssertionError("something never rests")
