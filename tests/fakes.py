"""Stand-ins shared by several tests."""

import asyncio
import heapq
import itertools
from collections.abc import Mapping
from copy import copy
from datetime import UTC, datetime, timedelta
from typing import Any

from scout.core.criteria import (
    MINUTES,
    Between,
    Commune,
    Communes,
    Criterion,
    Level,
    OneOf,
    Place,
    Search,
)
from scout.core.listing import Channel, Fact, Listing, Origin
from scout.core.state import RunOutcome, RunReport
from scout.core.travel import Outline, Reach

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


def a_square(center: Place, half: float) -> Outline:
    """Around this place, this many degrees each way."""
    x, y = center.longitude, center.latitude
    corners = (
        (x - half, y - half),
        (x + half, y - half),
        (x + half, y + half),
        (x - half, y + half),
    )
    return Outline.of(corners)


def a_reach(center: Place, speed: float = 0.01) -> Reach:
    """What the IGN would say of a place that one comes to at ``speed`` degrees a minute."""
    return Reach({minutes: a_square(center, speed * minutes) for minutes in MINUTES})


def worked_daily(store: Any, now: datetime, days: int = 7) -> None:
    """A pass was made on each of these days, the last one today."""
    for ago in range(days):
        then = now - timedelta(days=ago)
        store.runs.finish(store.runs.start("sites", then), RunOutcome.DONE, RunReport(), then)


class FakeBrain:
    """Gives these answers in turn, in place of ``Brain``. An exception is raised.

    An answer outside the format would never come from Claude Code, which has it written
    again: ``strict=False`` to see what would happen all the same.
    """

    def __init__(self, *answers: Any, strict: bool = True) -> None:
        self.answers = list(answers)
        self.asked: list[dict[str, Any]] = []  # the arguments of each question
        self._strict = strict

    async def ask(
        self,
        task: str,
        prompt: str,
        *,
        system: str,
        schema: Mapping[str, Any],
        model: str,
        effort: str = "low",
        seconds: float = 120.0,
    ) -> Any:
        question = {"task": task, "prompt": prompt, "system": system, "schema": schema}
        self.asked.append(question | {"model": model, "effort": effort, "seconds": seconds})
        assert self.answers, f"one question too many: {prompt[:200]}"
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        assert not self._strict or (wrong := misfit(answer, schema)) is None, wrong
        return answer


def misfit(answer: Any, schema: Mapping[str, Any], place: str = "answer") -> str | None:
    """The first part of an answer that its format refuses, or None. For our own formats."""
    kinds = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int}
    kind = kinds.get(schema["type"], (int, float))
    if not isinstance(answer, kind) or (kind is not bool and isinstance(answer, bool)):
        return f"{place} is not of type {schema['type']}: {answer!r}"
    if "enum" in schema and answer not in schema["enum"]:
        return f"{place} is not one of {schema['enum']}: {answer!r}"
    parts: list[tuple[Any, Mapping[str, Any], str]] = []
    if schema["type"] == "array":
        parts = [(one, schema["items"], f"{place}[{n}]") for n, one in enumerate(answer)]
    if schema["type"] == "object":
        if missing := set(schema["required"]) - answer.keys():
            return f"{place} lacks {sorted(missing)}"
        if unknown := answer.keys() - schema["properties"].keys():
            return f"{place} has {sorted(unknown)}, which is not in the format"
        parts = [
            (one, schema["properties"][name], f"{place}.{name}") for name, one in answer.items()
        ]
    return next(filter(None, (misfit(*part) for part in parts)), None)


class FakeVault(dict[str, str]):
    """The keychain of the computer. ``locked``: what it says instead of opening."""

    locked: Exception | None = None

    def get(self, name: str) -> str | None:
        self._open()
        return super().get(name)

    def put(self, name: str, secret: str) -> None:
        self._open()
        self[name] = secret

    def forget(self, name: str) -> None:
        self._open()
        self.pop(name, None)

    def _open(self) -> None:
        if self.locked is not None:
            raise copy(self.locked)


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
