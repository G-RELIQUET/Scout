"""A site whose addresses say no town, read one town after the other."""

import logging
from collections.abc import Iterator
from copy import copy
from dataclasses import replace

import pytest

from scout.core.criteria import Commune, Communes, Criterion, Level
from scout.core.errors import (
    DailyLimitError,
    PageGoneError,
    SiteBrokenError,
    SiteChangedError,
    SiteRefusedError,
    SiteUnreachableError,
    SoldError,
)
from scout.core.geo import Towns
from scout.core.listing import Channel, Fact, Kind, ListingDraft, Origin
from scout.core.state import RequestPurpose, SourceStatus
from scout.search.sources.base import Page, Target
from scout.search.sources.city_page import Results, TownPage, towns_to_ask
from tests.fakes import NANTES
from tests.search.steps.world import DAY, HOUR, Door, Site, World

ST_HERBLAIN = Commune("44162", "Saint-Herblain", "44800")
ORVAULT = Commune("44114", "Orvault", "44700")
THREE_TOWNS = Criterion("cities", Level.REQUIRED, Communes((NANTES, ORVAULT, ST_HERBLAIN)))
PER_PAGE = 2
LANDMARK = "house-in-lyon"


class NumberedSite(Site):
    """An invented site whose list holds numbers, and whose towns have pages of results."""

    landmark = f"https://www.exemple.example/{LANDMARK}"

    def __init__(self) -> None:
        super().__init__()
        self.names_the_town = False
        self.troubles: dict[str, Exception] = {}  # by search, in place of its first page
        self.unknown: set[str] = set()  # towns that this site doesn't have
        self.not_in_the_list: set[str] = set()  # shown by its town, and there alone
        self.reads = 0  # pages of results that it understood
        self.loops = False  # its next page is always the first one
        self.announces: int | None = None  # in place of the true total
        self.writes: str | None = None  # in place of the name of each town

    async def online(self, fetch: "TownDoor") -> frozenset[str]:
        await fetch.file(f"{self.info.home}/list.xml")
        return frozenset(self.adverts) - self.not_in_the_list

    def town_pages(self, target: Target) -> tuple[TownPage, ...]:
        return tuple(
            TownPage(f"{kind} {town.insee}", (self._first(kind, town.insee),))
            for kind in (Kind.HOUSE, Kind.APARTMENT)
            for town in towns_to_ask(target, kind)
        )

    def _first(self, kind: str, insee: str) -> str:
        return f"{self.info.home}/{kind}-in-{insee}"

    def read_results(self, page: Page, towns: Towns) -> Results:
        self.reads += 1
        search, _, number = page.url.rpartition("/")[2].partition("?")
        names = page.text.split()
        rank = int(number or 1)
        start = PER_PAGE * (rank - 1)
        more = len(names) > start + PER_PAGE
        address = f"{self.info.home}/{search}"
        return Results(
            leads=tuple(self._card(name) for name in names[start : start + PER_PAGE]),
            following=address if self.loops else f"{address}?{rank + 1}" if more else None,
            total=self.announces if self.announces is not None else len(names),
        )

    def _card(self, name: str) -> ListingDraft:
        advert = self.adverts[name]
        lead = self._in_the_list(advert)
        if self.writes is None:
            return lead
        return replace(
            lead,
            facts=(
                *(fact for fact in lead.facts if fact.name not in ("city", "postcode")),
                Fact("city", self.writes, Origin.ADDRESS),
            ),
        )


class TownDoor(Door):
    """The door of that site, whose journal holds the pages of results."""

    async def results(self, url: str) -> Page:
        world, site = self.world, self.site
        search = url.rpartition("/")[2].partition("?")[0]
        world.asked.append(url.rpartition("/")[2])
        journal, now = world.store.requests, world.clock.now()
        request = journal.start(site.info.key, RequestPurpose.RESULTS, url, now)
        await world.wait()
        journal.end(request, 200, now)
        self._fail(site.troubles.get(search))
        kind, _, insee = search.partition("-in-")
        if insee in site.unknown:
            raise PageGoneError("nothing there")
        if search == LANDMARK:
            return Page(url, next(iter(site.adverts)))
        held = [name for name, one in site.adverts.items() if f"/{kind}/" in one.url]
        return Page(url, " ".join(name for name in held if PLACES[insee] in site.adverts[name].url))

    def results_left(self) -> int:
        now = self.world.clock.now()
        used = self.world.store.requests.pages_in_a_day(
            self.site.info.key, now, [RequestPurpose.RESULTS]
        )
        return max(0, self.world.limit // 2 - used)


PLACES = {"44109": "nantes-", "44114": "orvault-", "44162": "saint-herblain-"}


class TownWorld(World):
    def site(self, info) -> TownDoor:
        return TownDoor(self, self.sites[0])


@pytest.fixture
def site() -> NumberedSite:
    return NumberedSite()


@pytest.fixture
def world(tmp_path, site) -> Iterator[TownWorld]:
    """A house wanted in Nantes, Orvault or Saint-Herblain, 350 000 € at most."""
    world = TownWorld.open(tmp_path / "scout.db", site)
    world.search(THREE_TOWNS, id=1)
    return world


def searches(world: World) -> list[str]:
    """Those made by the last pass, in their order."""
    return [name for name in world.asked if "-in-" in name]


# --- What a pass does ------------------------------------------------------------


def test_the_towns_wanted_are_read_and_what_they_show_is_opened(world, site):
    site.sell("A1", place="nantes-44000", listed_price=300_000)
    site.sell("B1", "B2", "B3", place="orvault-44400")
    site.sell("C1", place="saint-nazaire-44600")
    report = world.collect()
    assert report.errors == ()
    assert searches(world) == [
        "house-in-44109",
        "house-in-44162",
        "house-in-44114",
        "house-in-44114?2",
    ]
    assert world.online() == {"A1", "B1", "B2", "B3"}
    assert sorted(world.sent) == ["A1", "B1", "B2", "B3"]
    assert (report.found, report.new, report.opened) == (4, 0, 4)
    state = world.state()
    assert (state.status, state.listed, state.unplaced) == (SourceStatus.WORKING, 5, 0)
    first = world.listing("A1")
    assert first.starting_stock
    assert Fact("price", 300_000, Origin.ADDRESS) in first.facts


def test_what_comes_after_the_first_reading_is_news(world, site):
    site.sell("A1")
    world.collect()
    site.sell("A2")
    assert world.collect(after=HOUR).new == 0  # not twice in a day
    assert searches(world) == []
    assert world.listing("A2") is None
    report = world.collect(after=DAY)
    assert (report.new, world.listing("A2").starting_stock) == (1, False)
    assert len(searches(world)) == 3


def test_a_town_added_later_brings_what_was_already_there(world, site):
    world.search(Criterion("cities", Level.REQUIRED, Communes((NANTES,))), id=1)
    site.sell("A1")
    site.sell("B1", place="orvault-44400")
    world.collect()
    assert searches(world) == ["house-in-44109"]
    world.search(THREE_TOWNS, id=1)
    report = world.collect(after=HOUR)
    assert searches(world) == ["house-in-44162", "house-in-44114"]
    assert (report.new, world.listing("B1").starting_stock) == (0, True)


def test_a_town_given_up_then_wanted_again_starts_anew(world, site):
    only_nantes = Criterion("cities", Level.REQUIRED, Communes((NANTES,)))
    world.collect()
    world.search(only_nantes, id=1)
    world.collect(after=DAY)
    assert searches(world) == ["house-in-44109"]
    site.sell("B1", place="orvault-44400")
    world.search(THREE_TOWNS, id=1)
    report = world.collect(after=30 * DAY)
    assert (report.new, world.listing("B1").starting_stock) == (0, True)


def test_a_listing_of_another_kind_or_place_is_not_kept(world, site):
    site.sell("A1", kind="apartment")
    site.sell("A2", place="saint-nazaire-44600")
    site.writes = "Saint-Nazaire"
    site.sell("A3")
    report = world.collect()
    assert (world.online(), report.found) == (set(), 0)


def test_a_price_that_drops_on_the_results_is_followed(world, site):
    site.sell("A1", listed_price=340_000, price=340_000)
    world.collect()
    site.sell("A1", listed_price=320_000, price=320_000)
    world.collect(after=DAY)
    assert [point.price for point in world.listing("A1").prices] == [340_000, 320_000]


# --- Gone, or still there -----------------------------------------------------------


def test_what_is_in_no_list_any_more_is_withdrawn_without_asking_its_town(world, site):
    site.sell("A1", "A2")
    world.collect()
    del site.adverts["A1"]
    world.collect(after=HOUR)
    world.collect(after=HOUR)
    assert searches(world) == []
    assert world.online() == {"A2"}


def test_a_listing_that_only_its_town_shows_is_online_until_its_town_forgets_it(world, site):
    site.sell("A1", "A2")
    site.not_in_the_list = {"A1"}
    world.collect()
    for _ in range(3):
        world.collect(after=HOUR)
        assert world.online() == {"A1", "A2"}
    del site.adverts["A1"]
    world.collect(after=DAY)
    world.collect(after=HOUR)
    world.collect(after=HOUR)
    assert world.online() == {"A2"}


def test_a_withdrawn_listing_shown_again_comes_back(world, site):
    site.sell("A1", "A2")
    world.collect()
    gone = site.adverts.pop("A1")
    world.collect(after=HOUR)
    world.collect(after=HOUR)
    assert world.online() == {"A2"}
    site.adverts["A1"] = gone
    site.not_in_the_list = {"A1"}
    world.collect(after=DAY)
    assert world.online() == {"A1", "A2"}


# --- The daily limit ------------------------------------------------------------------


def test_half_of_the_day_is_for_the_results(world, site):
    world.limit = 4
    site.sell("A1", "A2")
    world.collect()
    assert searches(world) == ["house-in-44109", "house-in-44162"]
    assert sorted(world.sent) == ["A1", "A2"]
    world.collect(after=HOUR)
    assert world.asked == []
    world.collect(after=DAY)
    assert searches(world)[0] == "house-in-44114"  # never read: first


def test_a_search_begun_goes_beyond_its_half(world, site):
    world.limit = 6
    site.sell("A1")
    site.sell(*(f"B{n}" for n in range(6)), place="orvault-44400")
    world.collect()
    assert searches(world)[-1] == "house-in-44114?3"
    assert world.store.town_pages.progress() == {"exemple": (3, 3)}


def test_a_search_cut_by_the_limit_starts_again_and_brings_no_false_news(world, site):
    site.sell(*(f"A{n}" for n in range(5)))
    stops = iter([None, None])

    def results_left(door) -> int:
        return 1

    original = TownDoor.results

    async def results(door, url: str) -> Page:
        if next(stops, "stop") == "stop":
            raise DailyLimitError("Assez pour aujourd'hui.")
        return await original(door, url)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(TownDoor, "results", results)
        patch.setattr(TownDoor, "results_left", results_left)
        report = world.collect()
    assert report.errors == ()
    assert world.store.town_pages.progress() == {"exemple": (0, 3)}
    assert world.online() == {"A0", "A1", "A2", "A3"}
    report = world.collect(after=HOUR)
    assert searches(world)[0] == "house-in-44109"
    assert (report.new, len(world.online())) == (0, 5)


def test_an_empty_town_waits_longer_than_the_others_when_time_is_short(world, site):
    site.sell("C1", place="saint-herblain-44800")
    world.collect()
    world.limit = 2  # a single search a day
    world.collect(after=2 * DAY)
    assert searches(world) == ["house-in-44162"]
    order = [searches(world) for _ in range(4) if world.collect(after=DAY)]
    assert ["house-in-44109"] in order  # its turn comes all the same


def test_the_user_who_changes_everything_meanwhile_is_obeyed(world, site):
    async def turned_off() -> None:
        world.store.sources.enable("exemple", False)

    site.sell("A1")
    world.wait = turned_off
    world.collect()
    assert searches(world) == []


# --- When something goes wrong -----------------------------------------------------------


def test_a_town_that_the_site_does_not_know_waits_for_a_week(world, site):
    site.sell("A1")
    site.unknown = {"44162"}
    report = world.collect()
    assert report.errors == ()
    assert LANDMARK not in world.asked  # Nantes had just worked
    assert world.store.town_pages.progress() == {"exemple": (3, 3)}
    world.collect(after=2 * DAY)
    assert "house-in-44162" not in world.asked
    world.collect(after=6 * DAY)
    assert "house-in-44162" in world.asked


def test_when_the_first_town_is_unknown_a_large_city_tells_why(world, site):
    site.sell("A1")
    site.unknown = {"44109"}
    report = world.collect()
    assert searches(world)[:2] == ["house-in-44109", LANDMARK]
    assert world.asked.count(LANDMARK) == 1
    assert report.errors == ()


def test_a_town_that_loses_its_page_is_not_taken_for_unknown(world, site):
    """Its address has changed: what is new there would never be seen, and nothing would tell."""
    site.sell("A1")
    site.sell("B1", place="orvault-44400")
    world.collect()
    site.unknown = {"44114"}
    site.sell("B2", place="orvault-44400")
    assert world.collect(after=DAY).errors == ()
    assert world.store.town_pages.progress() == {"exemple": (2, 3)}
    assert world.online() == {"A1", "B1"}
    world.collect(after=DAY)
    assert "house-in-44114" in world.asked  # every day, not every week
    site.unknown = set()
    assert world.collect(after=DAY).new == 1
    assert world.online() == {"A1", "B1", "B2"}


def test_a_site_that_moves_the_towns_it_had_is_in_trouble(world, site):
    site.sell("A1")
    world.collect()
    site.unknown = set(PLACES)
    world.collect(after=DAY)
    assert world.state().status is SourceStatus.CHANGED
    assert LANDMARK not in world.asked


@pytest.mark.parametrize("landmark", [PageGoneError("gone"), None], ids=["gone", "empty"])
def test_a_site_that_has_moved_all_its_towns_is_in_trouble(world, site, landmark):
    site.unknown = set(PLACES)
    if landmark is not None:
        site.sell("A1")
        site.troubles[LANDMARK] = landmark
    else:
        site.read_results = lambda page, towns: Results(leads=(), following=None)
    world.collect()
    assert world.state().status is SourceStatus.CHANGED
    assert world.store.town_pages.progress() == {"exemple": (0, 3)}


@pytest.mark.parametrize(
    "trouble", [SiteBrokenError("500"), SiteChangedError("changed"), KeyError("a bug")]
)
def test_one_search_that_fails_stops_nothing(world, site, trouble, caplog):
    caplog.set_level(logging.CRITICAL)
    site.sell("A1")
    site.sell("B1", place="orvault-44400")
    site.troubles["house-in-44109"] = trouble
    report = world.collect()
    assert report.errors == ()
    assert world.state().status is SourceStatus.WORKING
    assert world.online() == {"B1"}
    assert world.store.town_pages.progress() == {"exemple": (2, 3)}
    world.collect(after=HOUR)
    assert searches(world) == []  # tomorrow
    site.troubles.clear()
    report = world.collect(after=DAY)
    assert (world.online(), report.new) == ({"A1", "B1"}, 0)


def test_three_in_a_row_and_the_site_is_in_trouble(world, site, caplog):
    caplog.set_level(logging.CRITICAL)
    site.sell("A1")
    for insee in PLACES:
        site.troubles[f"house-in-{insee}"] = SiteBrokenError("Ce site ne répond pas.")
    world.collect()
    state = world.state()
    assert (state.status, state.problem) == (SourceStatus.UNREACHABLE, "Ce site ne répond pas.")


@pytest.mark.parametrize(
    ("trouble", "status"),
    [
        (SiteUnreachableError("Rien."), SourceStatus.UNREACHABLE),
        (SiteRefusedError("Non."), SourceStatus.PAUSED),
    ],
)
def test_a_site_that_says_no_or_nothing_is_not_asked_about_another_town(
    world, site, trouble, status
):
    site.sell("A1")
    site.troubles["house-in-44109"] = trouble
    world.collect()
    assert searches(world) == ["house-in-44109"]
    assert world.state().status is status


@pytest.mark.parametrize(
    "change",
    [{"loops": True}, {"announces": 9}],
    ids=["round in circles", "less than half"],
)
def test_results_that_can_not_be_whole_are_not_believed(world, site, change):
    site.sell("A1", "A2", "A3")
    for name, value in change.items():
        setattr(site, name, value)
    world.collect()
    assert world.store.town_pages.progress()["exemple"][0] < 3
    assert "house-in-44109" in world.asked
    world.collect(after=HOUR)
    assert "house-in-44109" not in world.asked


def test_a_site_that_writes_its_towns_in_another_way_is_in_trouble(world, site):
    site.writes = "Ville inventée pour cet essai"
    site.sell(*(f"far_{n}" for n in range(30)), place="saint-nazaire-44600")
    site.sell(*(f"A{n}" for n in range(9)))
    world.collect()
    assert world.state().status is SourceStatus.WORKING  # nine: maybe an odd town
    site.sell("A9")
    world.collect(after=DAY)
    assert world.state().status is SourceStatus.CHANGED
    assert world.state().unplaced == 9  # those that the day before had left aside


def test_a_list_that_loses_most_of_its_listings_is_not_believed(world, site):
    site.sell(*(f"A{n}" for n in range(6)))
    world.collect()
    held = copy(site.adverts)
    site.adverts = {"A0": held["A0"]}
    world.collect(after=HOUR)
    assert world.state().status is SourceStatus.CHANGED
    assert len(world.online()) == 6


def test_a_sold_home_that_its_town_still_shows_stays_closed(world, site):
    site.sell("A1").in_the_page = SoldError("Vendu.")
    site.sell("A2")
    world.collect()
    assert world.online() == {"A2"}
    world.collect(after=DAY)
    assert world.online() == {"A2"}
    assert world.asked.count("A1") == 0


def test_a_draft_of_the_results_belongs_to_the_site(world, site):
    site.sell("A1")
    world.collect()
    listing = world.listing("A1")
    assert (listing.source, listing.channel) == ("exemple", Channel.SITE)
