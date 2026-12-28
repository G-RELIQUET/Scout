"""Step 1 for a site whose addresses say no town: its results, one town after the other."""

import logging
from collections.abc import Sequence
from contextlib import suppress
from datetime import datetime
from itertools import zip_longest

from scout.core.errors import (
    DailyLimitError,
    PageGoneError,
    ScoutError,
    SiteBrokenError,
    SiteChangedError,
    SourceError,
)
from scout.core.listing import ListingDraft
from scout.search.sources.base import CHANGED, Page, Survey
from scout.search.sources.city_page import Results, TownPage, TownSource
from scout.search.steps.discover import conclude, look_back, says_more
from scout.search.steps.kit import DAY, Visit, aside
from scout.search.steps.pages import is_still_asked
from scout.store.listings import Known
from scout.store.town_pages import TownMemory

log = logging.getLogger(__name__)

_WEEK = 7 * DAY
_IN_A_ROW = 3  # searches that can't be read: it is not the town any more, it is the site
_LONGEST = 100  # pages of results for one search: no town has so many
_ENOUGH = 10  # listings, to tell a few towns badly written from a site that has changed

Search = tuple[TownPage, TownMemory]


async def survey_by_town(visit: Visit, source: TownSource) -> None:
    """Follow the whole list, then make the searches that are due.

    The whole list
    - It holds numbers only, but all of them: a listing that is not there any more is
      withdrawn, whether its town was looked at or not. A few reach the results of their
      town before the list, or never reach the list: they are online as long as the last
      search for their town showed them.
    - It is believed under the same conditions as any survey.

    The searches
    - One never made shows what was there before Scout looked: ``starting_stock``. What it
      shows from then on is news.
    - In turn, one never made, in the order of the source, and the one most overdue. Never
      twice in a day. One that showed nothing is less in a hurry, and a town that the site
      doesn't know waits for a week.
    - Half of the daily limit at most. One that is cut starts again from its first page: it
      only counts as made once all its results were read.
    - A listing that the target wants is saved with what the results say of it, and saved
      again only when its price has moved there. The others are not kept.

    When something goes wrong
    - No page for a town: maybe the site doesn't know it, maybe its addresses have changed.
      Another search that works settles it, or else ``landmark``. Unless it had one until
      then: a town where nothing is for sale keeps its page, so that search has failed.
    - A search that can't be read stops nothing: it is made again the next day. Three in a
      row, or not a single one that works, and the site is in trouble. So it is when most of
      the towns that it writes are unknown.
    - Results that go round in circles, or that are less than half of those announced, are
      not believed.
    """
    online = await source.online(visit.fetch)
    visit.answered = True
    due, known = await aside(_follow, visit, source, online)
    turn = _Turn(visit, source, online, known)
    with suppress(DailyLimitError):  # the rest waits, and nothing is said
        for page, memory in due:
            if not visit.fetch.results_left() or not await aside(is_still_asked, visit):
                break
            await turn.search(page, memory)
    turn.settle()


def _follow(
    visit: Visit, source: TownSource, online: frozenset[str]
) -> tuple[list[Search], dict[str, Known]]:
    """What the whole list changes. Returns the searches to make, and what is already known."""
    memory, pages = visit.kit.store.town_pages, source.town_pages(visit.target)
    remembered = memory.want(visit.key, [page.name for page in pages])
    result = Survey(
        leads=(),
        listed=len(online),
        unplaced=memory.unplaced(visit.key),
        online=online | memory.unlisted(visit.key),
    )
    known, _ = look_back(visit, result)
    conclude(visit, result, {}, known)
    searches = [(page, remembered[page.name]) for page in pages]
    return _due(searches, visit.kit.clock.now()), known


def _due(searches: Sequence[Search], now: datetime) -> list[Search]:
    never = [one for one in searches if one[1].tried_at is None]
    again = [one for one in searches if _is_out_of_date(one[1], now)]
    again.sort(key=lambda one: _lateness(one[1], now), reverse=True)
    # Whichever is the longest, it does not keep the others waiting.
    return [one for pair in zip_longest(never, again) for one in pair if one is not None]


def _is_out_of_date(memory: TownMemory, now: datetime) -> bool:
    if memory.tried_at is None:
        return False
    age = now - memory.tried_at
    # A date in the future means that the time of the computer has changed.
    return not 0 * DAY <= age < (_WEEK if _has_no_page(memory) else DAY)


def _lateness(memory: TownMemory, now: datetime) -> float:
    """How overdue it is. What showed nothing the last time may wait three times as long."""
    worth = _WEEK if _has_no_page(memory) else DAY if memory.found else 3 * DAY
    return (now - memory.tried_at) / worth


def _has_no_page(memory: TownMemory) -> bool:
    return memory.read_at is not None and memory.address is None


class _Turn:
    """The searches made on one site during one pass."""

    def __init__(
        self,
        visit: Visit,
        source: TownSource,
        online: frozenset[str],  # its whole list
        known: dict[str, Known],
    ) -> None:
        self._visit = visit
        self._source = source
        self._online = online
        self._known = known  # of this site, and kept up to date
        self._wanted: set[str] = set()
        self._shown = self._unplaced = 0  # listings, by all these searches
        self._works = False  # one of them at least could be read
        self._failures = 0  # in a row
        self._trouble: SourceError | None = None  # the last one

    async def search(self, page: TownPage, memory: TownMemory) -> None:
        """Make this one, to its end."""
        try:
            await self._read(page, memory)
        except (SiteBrokenError, SiteChangedError) as error:
            log.warning("%s: the search « %s » failed: %s", self._visit.key, page.name, error)
            self._trouble = error
        except ScoutError:  # refused, silent, the daily limit, the database
            raise
        except Exception:  # an odd page: it must neither stop the others nor come back at once
            log.exception("%s: the search « %s » can't be read", self._visit.key, page.name)
            self._trouble = SiteChangedError(CHANGED)
        else:
            self._works, self._failures = True, 0
            return
        store, now = self._visit.kit.store, self._visit.kit.clock.now()
        await aside(store.town_pages.failed, self._visit.key, page.name, now)
        self._failures += 1
        if self._failures >= _IN_A_ROW:
            raise self._trouble

    def settle(self) -> None:
        """Once there is no other search to tell. Raises what the user has to know."""
        self._visit.found = len(self._wanted)
        if self._trouble is not None and not self._works:
            raise self._trouble
        if self._shown >= _ENOUGH and self._unplaced > self._shown / 2:
            log.warning("%s: %s unknown towns", self._visit.key, self._unplaced)
            raise SiteChangedError(CHANGED)

    async def _read(self, page: TownPage, memory: TownMemory) -> None:
        is_stock = memory.read_at is None
        last = [memory.address] if memory.address in page.addresses else []
        for address in dict.fromkeys([*last, *page.addresses]):
            with suppress(PageGoneError):
                shown = await self._read_all(address, is_stock)
                return await aside(self._remember, page, address, shown)
        if memory.address is not None:
            raise self._not_believed(f"« {page.name} » had a page until now")
        await self._check_landmark()
        return await aside(self._remember, page, None, {})

    async def _read_all(self, first: str, is_stock: bool) -> dict[str, ListingDraft]:
        """Every page of the results of one search. ``PageGoneError`` when it has none."""
        shown: dict[str, ListingDraft] = {}
        results, asked = await self._ask(first, shown, is_stock), {first}
        while results.following is not None:
            if results.following in asked or len(asked) >= _LONGEST:
                raise self._not_believed(f"{len(asked)} pages, and no end")
            asked.add(results.following)
            try:
                results = await self._ask(results.following, shown, is_stock)
            except PageGoneError:  # fewer listings than a moment ago
                break
        if results.total is not None and len(shown) < results.total / 2:
            raise self._not_believed(f"{len(shown)} listings out of {results.total}")
        return shown

    async def _ask(self, url: str, shown: dict[str, ListingDraft], is_stock: bool) -> Results:
        page = await self._visit.fetch.results(url)
        return await aside(self._keep, page, shown, is_stock)

    def _keep(self, page: Page, shown: dict[str, ListingDraft], is_stock: bool) -> Results:
        """Save what this page adds to what the search has shown so far."""
        visit, kit = self._visit, self._visit.kit
        results = self._source.read_results(page, kit.towns)
        added = {one.external_id: one for one in results.leads if one.external_id not in shown}
        if results.leads and not added:
            raise self._not_believed("the same page again")
        shown |= added
        for name, lead in added.items():
            if not visit.target.wants(lead):
                continue
            self._wanted.add(name)
            before = self._known.get(name)
            if before is not None and not says_more(lead, before):
                continue
            saved = kit.store.listings.save(lead, kit.clock.now(), starting_stock=is_stock)
            visit.new += saved.is_new and not is_stock
            self._known[name] = Known.of(saved.listing)
        return results

    def _remember(
        self, page: TownPage, address: str | None, shown: dict[str, ListingDraft]
    ) -> None:
        kit = self._visit.kit
        unplaced = sum(not kit.towns.of(lead.known) for lead in shown.values())
        self._shown += len(shown)
        self._unplaced += unplaced
        now = kit.clock.now()
        known = [self._known[name].id for name in shown if name in self._known]
        kit.store.listings.still_online(known, now)
        kit.store.town_pages.read(
            self._visit.key,
            page.name,
            now,
            address=address,
            found=len(shown),
            unplaced=unplaced,
            unlisted=shown.keys() - self._online,
        )

    async def _check_landmark(self) -> None:
        """``SiteChangedError`` when it is not this town that is unknown, but every address."""
        if self._works:
            return
        try:
            page = await self._visit.fetch.results(self._source.landmark)
            results = await aside(self._source.read_results, page, self._visit.kit.towns)
        except PageGoneError:
            raise self._not_believed("even the landmark is gone") from None
        if not results.leads:
            raise self._not_believed("nothing for sale at the landmark")

    def _not_believed(self, detail: str) -> SiteChangedError:
        log.warning("%s: results not believed: %s", self._visit.key, detail)
        return SiteChangedError(CHANGED)
