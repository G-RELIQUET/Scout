"""Ask the public services about the homes that are looked at, and the ways to what counts."""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from scout.core.criteria import Search, Trip
from scout.core.errors import (
    DailyLimitError,
    PageClosedError,
    PageGoneError,
    ScoutError,
    SiteChangedError,
    SiteRefusedError,
    SourceError,
)
from scout.core.french import about
from scout.core.home import as_one
from scout.core.listing import Facts, Listing
from scout.core.public import Said, Service
from scout.core.state import ControlKind, RunReport, SourceState, SourceStatus
from scout.core.travel import questions
from scout.search.enrich.base import CHANGED, Enricher, ServiceClosedError
from scout.search.steps.judging import judge_again
from scout.search.steps.kit import DAY, Doors, Kit, aside
from scout.search.steps.turn import is_welcome
from scout.store.public import Asked

log = logging.getLogger(__name__)

EVERY = timedelta(minutes=15)
"""Between two looks at the homes that have come since."""

AT_ONCE = 100
"""Questions to one service in a pass. The next pass goes on with the rest."""

_HOMES = 200  # read together
_REST = timedelta(hours=1)  # after a service has failed
_AGAIN = timedelta(days=7)  # for a question that it could not answer
_WAITS = (5, 10, 20, 40)
"""Seconds before a service that says it is closed is asked the same thing again. For a whole
day, Géorisques sent one request in two to its page for repairs, for some ten seconds each time."""
_ENOUGH = 300  # seconds that a pass waits for one service in all: the next one asks the rest
_IN_A_ROW = 3  # questions without an answer, and it is the service that has changed

NO_ANSWER = "Ce service n'a pas su répondre pour ce lieu. Scout lui redemandera dans une semaine."
_NOT_FOR_ROBOTS = (
    "Ce service demande aux programmes comme Scout de ne pas l'interroger."
    " Scout s'en abstient, et reviendra voir demain."
)


@dataclass(slots=True)
class _Round:
    """One service during one pass."""

    service: Enricher
    never: dict[str, None] = field(default_factory=dict)  # never asked yet, in order
    again: dict[str, datetime] = field(default_factory=dict)  # when each was asked, too long ago
    waited: int = 0  # seconds, for it to open again

    def questions(self, last: Collection[str] = ()) -> list[str]:
        """What has never been asked first, and ``last`` after all the others: a question that is
        never answered holds nobody up."""
        wanted = [*self.never, *sorted(self.again, key=self.again.__getitem__)]
        return sorted(wanted, key=last.__contains__)[:AT_ONCE]


class PublicPass:
    """A task of the loop. What each service says is kept (``store.public``), and judged with.

    What is asked
    - The way to each place that counts in an active search, at once: a search may wait for it
      before it looks anywhere. Once it is known, the sites are to be visited.
    - Around the homes that the user follows, that an active search keeps, or that it leaves to
      check. Not around those that it discards: there are thousands of them.
    - Once, then again when the answer is older than ``Enricher.lasts``.

    When something goes wrong
    - No service waits for another. One that fails is left alone for an hour, or for as long as
      it asks. What it gave before stays.
    - One that says it is closed is first asked the same thing again, after each of ``_WAITS``.
      After ``_ENOUGH`` of them in all, the rest is for the next pass.
    - A question that it can't answer is asked again a week later. ``_IN_A_ROW`` of them, over
      several passes if needed, and it is the service that has changed.
    - The question that it was asked when it failed comes last from then on. A service that fails
      at it again, and has answered others, is not in trouble: that question alone is.
    """

    def __init__(self, kit: Kit, web: Doors, services: Sequence[Enricher]) -> None:
        self._kit = kit
        self._web = web
        self._services = tuple(services)
        self._looked_at: datetime | None = None
        # The questions that each failed at, and whether it had answered others in the same pass.
        self._failed_at: dict[Service, dict[str, bool]] = defaultdict(dict)

    def wanted(self) -> bool:
        """Whether a way was never asked about, or homes may have come since the last pass."""
        now, searches = self._kit.clock.now(), self._kit.store.searches.all(active_only=True)
        if self._looked_at is None or not self._looked_at <= now < self._looked_at + EVERY:
            return bool(searches)
        words = {one for trip in _trips(searches) for one in questions(trip).values()}
        return any(
            service.service is Service.TRIPS
            and not words <= self._kit.store.public.asked(Service.TRIPS, words).keys()
            and self._is_ready(service, now)
            for service in self._services
        )

    async def run(self) -> RunReport:
        """What comes of each question is saved at once, so that a pass may be cut at any
        moment."""
        kit, now = self._kit, self._kit.clock.now()
        self._looked_at = now
        trips = _trips(await aside(kit.store.searches.all, active_only=True))
        rounds = await self._prepare(trips, now)
        # Even cut, ``gather`` waits for every service. An error that comes out is not theirs.
        answers = await asyncio.gather(*map(self._hear, rounds), return_exceptions=True)
        for answer in answers:
            if isinstance(answer, BaseException):
                raise answer
        told = {
            one.service.service
            for one, (answered, _) in zip(rounds, answers, strict=True)
            if answered
        }
        if told - {Service.TRIPS}:
            await judge_again(kit)
        return RunReport(
            asked=sum(answered for answered, _ in answers),
            errors=tuple(
                about(one.service.sites[0].label, problem)
                for one, (_, problem) in zip(rounds, answers, strict=True)
                if problem is not None
            ),
        )

    def _is_ready(self, service: Enricher, now: datetime) -> bool:
        """Left on by the user, neither paused nor at rest, and not asked too much today."""
        state = self._kit.store.sources.get(service.service)
        return (
            state is not None
            and is_welcome(state, now)
            and not _is_at_rest(state, now)
            and self._web.site(service.sites[0]).pages_left() > 0
        )

    async def _prepare(self, trips: Sequence[Trip], now: datetime) -> list[_Round]:
        """What to ask the services that can be asked: homes are read until each has enough."""
        board, offset, homes = self._kit.store.board, 0, None
        rounds = [
            _Round(service)
            for service in self._services
            if await aside(self._is_ready, service, now)
        ]
        while any(len(one.never) < AT_ONCE for one in rounds) and (
            homes is None or len(homes) == _HOMES
        ):
            homes = await aside(board.in_sight, limit=_HOMES, offset=offset)
            offset += _HOMES
            facts = [_known(home) for home in homes]
            for one in rounds:
                await aside(self._look_for_questions, one, facts, trips, now)
        return rounds

    def _look_for_questions(
        self, one: _Round, homes: Sequence[Facts], trips: Sequence[Trip], now: datetime
    ) -> None:
        wanted = dict.fromkeys(one.service.questions(homes, trips, self._kit.towns))
        lines = self._kit.store.public.asked(one.service.service, wanted)
        for question in wanted:
            line = lines.get(question)
            if line is None:
                one.never[question] = None
            elif _is_old(line, one.service.lasts, now):
                one.again[question] = line.tried_at

    async def _hear(self, one: _Round) -> tuple[int, str | None]:
        """See ``_go_round``. A search may wait for its trips: they wait for no other service."""
        answered, problem = await self._go_round(one)
        if answered and one.service.service is Service.TRIPS:
            # The loop judges again, then visits the sites.
            controls, now = self._kit.store.controls, self._kit.clock.now()
            await aside(controls.ask, ControlKind.SEARCH_CHANGED, now)
        return answered, problem

    async def _go_round(self, one: _Round) -> tuple[int, str | None]:
        """How many questions the service answered, and its trouble, if it has any."""
        kit, service, answered, is_well = self._kit, one.service, 0, False
        state = await aside(kit.store.sources.get, service.service)
        in_vain = state.unreadable if state else 0
        failed_at = self._failed_at[service.service]
        for some in service.together(one.questions(failed_at), kit.towns):
            if one.waited >= _ENOUGH:
                log.info("%s: closed too often, the rest waits", service.service)
                break
            try:
                said = await self._insist(one, some)
            except DailyLimitError as error:  # no trouble: the rest waits for tomorrow
                log.info("%s: %s", service.service, error)
                break
            except (SiteChangedError, PageGoneError):
                in_vain += 1
            except ScoutError as error:
                if not isinstance(error, SourceError):  # the database
                    raise
                is_the_first = not failed_at.keys() >= {*some}
                is_well = answered > 0 or any(map(failed_at.get, some))
                failed_at.update(dict.fromkeys(some, is_well))
                is_refused = isinstance(error, (PageClosedError, SiteRefusedError))
                if is_the_first or is_refused or not is_well:
                    return answered, await aside(self._record, service, error)
            except Exception:
                log.exception("%s: unexpected error", service.service)
                in_vain += 1
            else:
                in_vain, answered = 0, answered + len(said)
                for question in some:
                    failed_at.pop(question, None)
                await aside(self._keep, service, said)
                continue
            await aside(self._note_silence, service, some, in_vain)
            if in_vain >= _IN_A_ROW:
                return answered, await aside(self._record, service, SiteChangedError(CHANGED))
        if answered or is_well:
            await aside(self._note_success, service, in_vain)
        return answered, None

    async def _insist(self, one: _Round, some: Sequence[str]) -> Mapping[str, Said]:
        """Its answer, even when it said at first that it was closed."""
        for wait in _WAITS:
            try:
                return await one.service.answer(some, self._web.site, self._kit.towns)
            except ServiceClosedError:
                one.waited += wait
                await self._kit.clock.sleep(wait)
        return await one.service.answer(some, self._web.site, self._kit.towns)

    def _keep(self, service: Enricher, said: Mapping[str, Said]) -> None:
        self._kit.store.public.keep(service.service, said, self._kit.clock.now())

    def _note_success(self, service: Enricher, in_vain: int) -> None:
        sources, now = self._kit.store.sources, self._kit.clock.now()
        sources.unreadable(service.service, in_vain)
        for site in service.sites:
            sources.worked(site.key, now)

    def _note_silence(self, service: Enricher, some: Sequence[str], in_vain: int) -> None:
        """Its last questions had no answer to make sense of. Not in the log: one of them may
        hold the address of a relative."""
        log.warning("%s: %d questions in vain, %d times now", service.service, len(some), in_vain)
        self._kit.store.public.failed(service.service, some, NO_ANSWER, self._kit.clock.now())
        self._kit.store.sources.unreadable(service.service, in_vain)

    def _record(self, service: Enricher, error: SourceError) -> str:
        """Save the state of a service in trouble. Returns what the user is told."""
        sources, key, now = self._kit.store.sources, service.service, self._kit.clock.now()
        log.warning("%s: %s", key, error, exc_info=error)
        if isinstance(error, PageClosedError):
            sources.refused(key, now, now + DAY, _NOT_FOR_ROBOTS)
            return _NOT_FOR_ROBOTS
        state = sources.get(key)
        is_paused = state is not None and not is_welcome(state, now)
        if not (isinstance(error, SiteRefusedError) and is_paused):
            # Else the door has done it already, unless it was that of its other site.
            is_changed = isinstance(error, SiteChangedError)
            status = SourceStatus.CHANGED if is_changed else SourceStatus.UNREACHABLE
            sources.failed(key, now, status, str(error))
        return str(error)


def forget_trips(kit: Kit) -> None:
    """The address of a trip that no search has any more goes, with what the IGN said of it."""
    words = {one for trip in _trips(kit.store.searches.all()) for one in questions(trip).values()}
    kit.store.public.forget(Service.TRIPS, words)


def _trips(searches: Iterable[Search]) -> list[Trip]:
    return [trip for search in searches for trip in search.trips]


def _known(home: Sequence[Listing]) -> Facts:
    """Of the listings still online, unless there is none left: the user may follow it still."""
    return as_one([one for one in home if one.withdrawn_at is None] or home).known


def _is_old(line: Asked, lasts: timedelta, now: datetime) -> bool:
    return line.tried_at + (lasts if line.problem is None else _AGAIN) <= now


def _is_at_rest(state: SourceState, now: datetime) -> bool:
    has_failed = state.status in (SourceStatus.UNREACHABLE, SourceStatus.CHANGED)
    return (
        has_failed and state.tried_at is not None and state.tried_at <= now < state.tried_at + _REST
    )
