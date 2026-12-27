"""The local agencies near the searches: whose sites can be read, and what they have for sale."""

import asyncio
import logging
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import replace
from datetime import timedelta

from scout.core.agency import Agency, AgencyState, Look, Standing
from scout.core.criteria import Search
from scout.core.errors import DailyLimitError, ScoutError, SourceError
from scout.core.scope import Scope
from scout.core.state import RunReport, SourceStatus
from scout.search.local.admission import look_at
from scout.search.local.base import Reader
from scout.search.local.directory import near
from scout.search.rules import scope_of
from scout.search.sources.base import Fetch, Page, Target
from scout.search.steps.grouping import group_the_rest
from scout.search.steps.judging import judge_again
from scout.search.steps.kit import Doors, Kit, Visit, aside
from scout.search.steps.turn import go_round

log = logging.getLogger(__name__)

AT_ONCE = 10
"""Sites of agencies visited together. Each one still gets a request every three seconds."""
AT_A_STRETCH = timedelta(minutes=30)
"""No new site is begun after that: the pass ends, and another one goes on with the rest."""
_LOOK_AT_MOST = 10 * 60.0  # seconds

_SILENT = "Ce site n'a pas répondu. Scout réessaiera dans quelques heures."
_ENOUGH = "Scout a assez lu ce site pour aujourd'hui. Il finira de le découvrir demain."


class AgencyTour:
    """A task of the loop, beside that of the networks: there may be hundreds of agencies.

    Those near the active searches are followed. The site of each one is looked at, then again
    from time to time: whether it may be read, and by which reader. One that can be is visited
    twice a day, like the site of a network.
    """

    def __init__(
        self,
        kit: Kit,
        web: Doors,
        readers: Sequence[Reader],
        agencies: Callable[[], tuple[Agency, ...]],
    ) -> None:
        self._kit = kit
        self._web = web
        self._readers = readers
        self._agencies = agencies
        self._searches: list[Search] | None = None  # those that the followed ones are near to

    def wanted(self) -> bool:
        """Whether a search has moved, or a site is to be looked at or visited."""
        agencies, now = self._kit.store.agencies, self._kit.clock.now()
        return agencies.are_wanted() and (
            self._active() != (self._searches or [])
            or bool(agencies.to_look_at(now, 1))
            or bool(agencies.to_visit(now, 1))
        )

    async def run(self) -> RunReport:
        """Look at the sites that nobody knows yet, and visit those that can be read.

        The nearest first. What comes of each one is saved at once, so that a pass may be cut
        at any moment. Their troubles are told on the page « Sources », not in the report: out
        of a hundred small sites, there is always one that doesn't answer.
        """
        kit, began = self._kit, self._kit.clock.now()
        scope = await self._follow()
        looks = await aside(kit.store.agencies.to_look_at, began)
        known = {one.state.info.key for one in looks}
        others = await aside(kit.store.agencies.to_visit, began)
        others = [one for one in others if one.state.info.key not in known]
        tour = _Tour(kit, self._web, self._readers, Target(scope, kit.towns, local=True))
        turns = asyncio.Semaphore(AT_ONCE)

        async def turn(one: AgencyState, *, is_known: bool) -> Visit | None:
            async with turns:
                if kit.clock.now() - began >= AT_A_STRETCH:
                    return None
                return await tour.go(one, is_known=is_known)

        # Even cut, ``gather`` waits for every site. An error that comes out is no fault of theirs.
        answers = await asyncio.gather(
            *(turn(one, is_known=False) for one in looks),
            *(turn(one, is_known=True) for one in others),
            return_exceptions=True,
        )
        for answer in answers:
            if isinstance(answer, BaseException):
                raise answer
        await tour.end()
        await aside(kit.store.listings.lose_sight, kit.clock.now())
        joined = await group_the_rest(kit)
        await judge_again(kit)
        visits = [visit for visit in answers if visit is not None]
        return RunReport(
            found=sum(visit.found for visit in visits),
            new=sum(visit.new for visit in visits),
            opened=sum(visit.opened for visit in visits),
            joined=joined + sum(visit.joined for visit in visits),
        )

    def _active(self) -> list[Search]:
        return self._kit.store.searches.all(active_only=True)

    async def _follow(self) -> Scope:
        """Follow the agencies near the searches, when these have moved. Returns where they look.

        A site that was never asked about all of this is to be visited at once.
        """
        kit = self._kit
        searches = await aside(self._active)
        scope = await aside(scope_of, searches, kit.towns)
        if searches != self._searches:
            around = near(await aside(self._agencies), scope, kit.towns)
            await aside(kit.store.agencies.follow, around, scope)
            self._searches = searches
        return scope


class _TurnedOffError(ScoutError):
    """The user no longer wants this site read. Nothing was asked, and nobody is to blame."""


class _WhileWanted:
    """The door of an agency, closed as soon as the user turns it off, or all of them.

    A look takes a minute, and a long list may take several: they must not go on to their end.
    """

    def __init__(self, kit: Kit, key: str, door: Fetch) -> None:
        self._store = kit.store
        self._key = key
        self._door = door

    async def file(self, url: str) -> bytes:
        await aside(self._check)
        return await self._door.file(url)

    async def page(self, url: str) -> Page:
        await aside(self._check)
        return await self._door.page(url)

    async def results(self, url: str) -> Page:
        await aside(self._check)
        return await self._door.results(url)

    def pages_left(self) -> int:
        return self._door.pages_left()

    def results_left(self) -> int:
        return self._door.results_left()

    def _check(self) -> None:
        if not (self._store.agencies.are_wanted() and self._store.sources.get(self._key).enabled):
            raise _TurnedOffError(self._key)


class _Tour:
    """What happens to each site during one pass."""

    def __init__(self, kit: Kit, web: Doors, readers: Sequence[Reader], target: Target) -> None:
        self._kit = kit
        self._web = web
        self._readers = readers
        self._by_key = {reader.key: reader for reader in readers}
        self._target = target
        self._silent: list[AgencyState] = []  # since the last site that answered

    async def go(self, one: AgencyState, *, is_known: bool) -> Visit | None:
        """Look at a site unless it is known, then visit it if it can be read.

        One that the user turns off meanwhile is left there. It is to be taken up again as soon
        as it is turned on.
        """
        info = one.state.info
        door = _WhileWanted(self._kit, info.key, self._web.site(info))
        reader = self._by_key.get(one.look.reader or "")
        if not is_known or reader is None:
            one = await self._look(one, door)
            reader = one and self._by_key.get(one.look.reader or "")
        if one is None or reader is None:
            return None
        visit = Visit(
            kit=self._kit,
            source=reader.source(info, one.look.clues),
            fetch=door,
            target=self._target,
            began=self._kit.clock.now(),
            unreadable=one.state.unreadable,
        )
        with suppress(_TurnedOffError):
            if await go_round(visit):
                await self._heard()
            await aside(self._kit.store.agencies.visited, info.key, self._kit.clock.now())
        return visit

    async def end(self) -> None:
        """Those that stayed silent to the end: maybe the user's own connection is at fault."""
        for one in self._silent:
            await self._not_yet(one, SourceStatus.UNREACHABLE, _SILENT)

    async def _look(self, one: AgencyState, door: Fetch) -> AgencyState | None:
        """The agency as it is known from now on. None: it can't be read, or not today."""
        info = one.state.info
        try:
            async with asyncio.timeout(_LOOK_AT_MOST):
                look = await look_at(info, door, self._readers)
        except _TurnedOffError:
            return None
        except DailyLimitError:
            await self._not_yet(one, SourceStatus.NEW, _ENOUGH)
            return None
        except (SourceError, TimeoutError) as error:
            log.warning("%s: not looked at: %r", info.key, error)
            await self._not_yet(one, SourceStatus.UNREACHABLE, str(error) or _SILENT)
            return None
        except ScoutError:  # the database
            raise
        except Exception:
            log.exception("%s: this site can't be looked at", info.key)
            look = Look(standing=Standing.UNREADABLE)
        if look.standing is Standing.SILENT:
            self._silent.append(one)
            return None
        await self._heard()
        return await aside(self._save, one, look)

    async def _heard(self) -> None:
        """A site has answered: the connection works, and those silent before are to blame."""
        silent, self._silent = self._silent, []
        for one in silent:
            await aside(self._save, one, Look(standing=Standing.SILENT))

    def _save(self, one: AgencyState, look: Look) -> AgencyState | None:
        """A look that finds nothing on a site that Scout reads well proves nothing: a site
        being repaired answers with a page that has no legal notice either. Nobody reads a site
        for long without its conditions, though: a week later, a second look settles it."""
        works = one.look.standing is Standing.READ and one.state.status is SourceStatus.WORKING
        is_an_answer = look.standing in (Standing.READ, Standing.REFUSED) or look.clause
        is_sure = look.standing is Standing.CONDITIONS and one.look.notice is None
        if works and not is_an_answer and not is_sure:
            look = replace(one.look, notice=look.notice)
        now, agencies = self._kit.clock.now(), self._kit.store.agencies
        agencies.looked(one.state.info.key, look, now)
        return agencies.get(one.state.info.key) if look.standing is Standing.READ else None

    async def _not_yet(self, one: AgencyState, status: SourceStatus, problem: str) -> None:
        sources, now = self._kit.store.sources, self._kit.clock.now()
        await aside(sources.failed, one.state.info.key, now, status, problem)
