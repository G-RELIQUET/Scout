"""Invented sites, their doors to the web, and the data folder that the steps fill."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from copy import copy
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from math import inf
from pathlib import Path
from typing import Any

from scout.core.criteria import Between, Commune, Communes, Criterion, Level, Search
from scout.core.errors import (
    DailyLimitError,
    PageClosedError,
    PageGoneError,
    SiteBrokenError,
    SiteRefusedError,
    SiteUnreachableError,
)
from scout.core.geo import Towns, load_towns
from scout.core.listing import Channel, Fact, Kind, Listing, ListingDraft, Origin
from scout.core.pairs import Comparison, Likeness
from scout.core.public import Known
from scout.core.state import RequestPurpose, RunReport, SourceInfo, SourceState
from scout.core.verdict import Finding, Judgment, Outcome, Verdict, decide
from scout.search.sources.base import Page, Survey, Target
from scout.search.steps import Judge, Kit, collect
from scout.search.steps.kit import Compare
from scout.store import Store
from tests.fakes import NANTES, FakeClock, a_search

HOUR, DAY = timedelta(hours=1), timedelta(days=1)
REZE = Commune("44143", "Rezé", "44400")
NANTES_AND_REZE = Criterion("cities", Level.REQUIRED, Communes((NANTES, REZE)))
AT_LEAST_FOUR_ROOMS = Criterion("rooms", Level.REQUIRED, Between(minimum=4))
AT_MOST_TWO_DAYS_OLD = Criterion("age", Level.REQUIRED, Between(maximum=2))

_ADDRESS = re.compile(
    r"https://www\.\w+\.example/(?P<kind>[a-z]+)(-(?P<rooms>\d+))?"
    r"/(?P<city>.+)-(?P<postcode>\d{5})/(?P<name>\w+)"
)


@dataclass
class Advert:
    """One property for sale on an invented site."""

    url: str
    states: dict[str, Any]  # what its page says
    at_the_door: Exception | None = None  # comes in place of the page
    in_the_page: Exception | None = None  # what stops its reader
    leads_to: str | None = None  # the listing whose page comes instead
    description: str = ""
    listed_price: int | None = None  # what the list says of it, before its page is opened


class Site:
    """An invented site and its reader. One address: /house-5/nantes-44000/A1."""

    def __init__(self, key: str = "exemple") -> None:
        self.info = SourceInfo(
            key=key,
            label=f"Agence {key}",
            home=f"https://www.{key}.example",
            kinds=frozenset({Kind.HOUSE, Kind.APARTMENT}),
        )
        self.adverts: dict[str, Advert] = {}
        self.failure: Exception | None = None  # comes in place of the list
        self.counts = True  # whether it says how long its list is
        self.unplaced = 0  # listings more, in towns that nobody knows
        self.names_the_town = True  # in its addresses. Otherwise, in its list only

    def sell(
        self,
        *names: str,
        kind: str = "house",
        place: str = "nantes-44000",
        listed_price: int | None = None,
        **states: Any,
    ) -> Advert:
        """Put these in the list, or replace them. Returns the last one."""
        for name in names:
            url = f"{self.info.home}/{kind}/{place}/{name}"
            states = {"price": 300_000} | states
            self.adverts[name] = Advert(url, states, listed_price=listed_price)
        return self.adverts[names[-1]]

    async def discover(self, target: Target, fetch: "Door") -> Survey:
        await fetch.file(f"{self.info.home}/list.xml")
        leads = [self._in_the_list(advert) for advert in self.adverts.values()]
        return Survey(
            leads=tuple(lead for lead in leads if target.wants(lead)),
            listed=len(leads) + self.unplaced if self.counts else None,
            unplaced=self.unplaced,
            online=None if self.names_the_town else frozenset(self.adverts),
        )

    def read_address(self, url: str) -> ListingDraft | None:
        found = _ADDRESS.fullmatch(url)
        if found is None:
            return None
        said = {name: value for name, value in found.groupdict().items() if value is not None}
        if "rooms" in said:
            said["rooms"] = int(said["rooms"])
        if not self.names_the_town:
            del said["city"], said["postcode"]
        return self._draft(said.pop("name"), url, said, Origin.ADDRESS)

    def _in_the_list(self, advert: Advert) -> ListingDraft:
        found = _ADDRESS.fullmatch(advert.url)
        said = {"city": found["city"], "postcode": found["postcode"], "price": advert.listed_price}
        lead = self.read_address(advert.url)
        more = tuple(Fact(k, v, Origin.ADDRESS) for k, v in said.items() if v is not None)
        return replace(lead, facts=(*lead.facts, *more))

    def read_page(self, page: Page) -> ListingDraft:
        advert = self.adverts[page.text]
        if advert.in_the_page is not None:
            raise copy(advert.in_the_page)  # raised again, the same one would grow each time
        draft = self._draft(page.text, page.url, advert.states, Origin.FIELD)
        return replace(draft, description=advert.description)

    def _draft(self, name: str, url: str, said: dict[str, Any], origin: Origin) -> ListingDraft:
        return ListingDraft(
            source=self.info.key,
            external_id=name,
            channel=Channel.SITE,
            url=url,
            facts=tuple(Fact(key, value, origin) for key, value in said.items()),
        )


@dataclass
class Door:
    """The door of one site: like the real one, it notes the refusals and counts the pages."""

    world: "World"
    site: Site

    async def file(self, url: str) -> bytes:
        await self.world.wait()
        self._fail(self.site.failure)
        return b""

    async def results(self, url: str) -> Page:
        raise NotImplementedError("this site has no page of results: see test_by_town")

    def results_left(self) -> int:
        return self.pages_left()

    async def page(self, url: str) -> Page:
        name = url.rpartition("/")[2]
        no_longer_sold = Advert(url, {}, at_the_door=PageGoneError("Plus en ligne."))
        advert = self.site.adverts.get(name, no_longer_sold)
        self.world.asked.append(name)
        self.world.on_page(name)
        if self.pages_left() < 1:
            raise DailyLimitError("Assez de pages pour aujourd'hui.")
        if isinstance(advert.at_the_door, PageClosedError):  # nothing leaves
            raise copy(advert.at_the_door)
        journal, now = self.world.store.requests, self.world.clock.now()
        request, status = journal.start(self.site.info.key, RequestPurpose.PAGE, url, now), None
        try:
            await self.world.wait()
            status = _status(advert)
        finally:
            journal.end(request, status, now)
        self._fail(advert.at_the_door)
        self.world.sent.append(name)
        served = advert.leads_to or name
        return Page(self.site.adverts[served].url, served)

    def pages_left(self) -> int:
        now = self.world.clock.now()
        used = self.world.store.requests.pages_in_a_day(self.site.info.key, now)
        return max(0, self.world.limit - used)

    def _fail(self, failure: Exception | None) -> None:
        if isinstance(failure, SiteRefusedError):
            now = self.world.clock.now()
            self.world.store.sources.refused(self.site.info.key, now, now + DAY, str(failure))
        if failure is not None:
            raise copy(failure)


def _status(advert: Advert) -> int | None:
    match advert.at_the_door:
        case PageGoneError():
            return 404
        case SiteRefusedError():
            return 403
        case SiteBrokenError():
            return 500
        case SiteUnreachableError():
            return None
    return 200


def judge(search: Search, listing: Listing, towns: Towns, now: datetime, public: Known) -> Verdict:
    """Three criteria are enough for the steps. The real rules have their own tests."""
    known = listing.known
    age = (now - listing.first_seen_at).days
    values = {"price": known.price, "rooms": known.rooms, "age": age}
    judgments = tuple(
        Judgment(c.key, c.level, _finding(c.setting, values[c.key]), "Raison inventée")
        for c in search.criteria
        if c.key in values
    )
    return Verdict(decide(judgments), judgments)


def _finding(asked: Between, value: int | None) -> Finding:
    if value is None:
        return Finding.UNKNOWN
    fits = (asked.minimum or 0) <= value <= (asked.maximum or inf)
    return Finding.MET if fits else Finding.NOT_MET


def compare(one: Listing, other: Listing) -> Comparison:
    """By their ``year_built``: the same one is the same home, and one that only one of them
    gives is a doubt. The real rules have their own tests."""
    years = one.known.year_built, other.known.year_built
    if years[0] == years[1] is not None:
        return Comparison(Likeness.SAME, ("même année",))
    return Comparison(Likeness.UNSURE if None in years and any(years) else Likeness.DIFFERENT)


async def _next_turn() -> None:
    await asyncio.sleep(0)


@dataclass
class World:
    """One data folder and the sites. Its methods are what the tests do and look at."""

    path: Path  # of its database
    store: Store
    sites: list[Site]
    clock: FakeClock = field(default_factory=FakeClock)
    judge: Judge = judge
    compare: Compare = compare
    limit: int = 300  # pages a day, for each site
    asked: list[str] = field(default_factory=list)  # pages asked for by the last pass, in order
    sent: list[str] = field(default_factory=list)  # those that came, since the beginning
    on_page: Callable[[str], object] = lambda name: None  # called when a page is asked for
    wait: Callable[[], Awaitable[None]] = _next_turn  # what a request takes

    @classmethod
    def open(cls, path: Path, *sites: Site) -> "World":
        """With one search: a house in Nantes, 350 000 € at most."""
        store = Store.open(path)
        store.sources.register([site.info for site in sites])
        world = cls(path, store, list(sites))
        world.search()
        return world

    @property
    def kit(self) -> Kit:
        return Kit(
            store=self.store,
            towns=load_towns(),
            clock=self.clock,
            judge=self.judge,
            compare=self.compare,
        )

    def site(self, info: SourceInfo) -> Door:
        """The world stands for ``Web`` too."""
        (site,) = [site for site in self.sites if site.info == info]
        return Door(self, site)

    def search(self, *criteria: Criterion, **options: Any) -> int:
        """Save one more search, or change the first one with ``id=1``. See ``a_search``."""
        return self.store.searches.save(a_search(*criteria, **options), self.clock.now()).id

    def collect(self, *, after: timedelta = timedelta()) -> RunReport:
        """One whole pass, some time after the last one."""
        self.clock.computer_sleeps(after)
        self.asked.clear()
        return asyncio.run(collect(self.kit, self.sites, self))

    def listing(self, name: str, source: str = "exemple") -> Listing | None:
        return self.store.listings.find(source, name)

    def online(self, source: str = "exemple") -> set[str]:
        """The names of the listings that Scout shows as online."""
        return {name for name, one in self.store.listings.known(source).items() if one.online}

    def outcomes(self, name: str, source: str = "exemple") -> dict[int, Outcome]:
        """What each search concludes of this one."""
        verdicts = self.store.matches.of(self.listing(name, source).property_id)
        return {search_id: verdict.outcome for search_id, verdict in verdicts.items()}

    def state(self, key: str = "exemple") -> SourceState:
        return self.store.sources.get(key)
