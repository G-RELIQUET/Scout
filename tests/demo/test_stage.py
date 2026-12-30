"""``scout demo``: the real Scout, except for the sites, the way to them and the gauge."""

import asyncio
import threading
import time
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from statistics import median

import pytest

from scout import demo
from scout.core.agency import Standing
from scout.core.criteria import MINUTES, Place, TravelMode, Trip
from scout.core.decision import KEPT_CHOICES
from scout.core.errors import SoldError
from scout.core.geo import load_towns
from scout.core.listing import Kind, Origin
from scout.core.market import Market, market_of
from scout.core.price_story import LEAST, Cause
from scout.core.public import Service
from scout.core.risks import place_of
from scout.core.scope import Scope, Zone
from scout.core.settings import Settings
from scout.core.state import LoopStatus, PauseReason, SourceInfo, SourceStatus
from scout.core.travel import Outline, address_of, questions, reaches, ride_of
from scout.demo.claude import StandIn
from scout.demo.homes import AGAIN, Invented
from scout.demo.photos import drawn
from scout.demo.services import SERVICES
from scout.demo.sites import AGENCIES, SITES, Network, Shop, offices
from scout.demo.stage import EARLIER, Stage
from scout.search.sources.base import Page, Target
from scout.search.sources.text import facts
from scout.store import Store
from scout.store.board import Tab
from tests.fakes import FakeClock

OPENING = datetime(2026, 12, 23, 17, 0, tzinfo=UTC)
NANTES, GUERET, AJACCIO = "44109", "23096", "2A004"
SEARCHED = [kind for kind in Kind if kind is not Kind.OTHER]


@pytest.fixture(scope="module")
def towns():
    return load_towns()


class OpenDoor:
    """A site that answers, without a journal."""

    async def file(self, url: str) -> bytes:
        return b""


def site(towns, index: int = 0) -> Network:
    return Network(*SITES[index], FakeClock(OPENING), OPENING, towns)


def shops(towns, *codes: str) -> list[Shop]:
    """All the agencies of these towns, those that Scout can't read included."""
    infos = (
        SourceInfo(key=one.site, label=one.name, home=one.home, kinds=frozenset(Kind))
        for one in offices(codes, towns)
    )
    return [Shop(info, (), FakeClock(OPENING), OPENING, towns) for info in infos]


def sold_by(one: Network, towns, kind: Kind, town: str) -> list:
    target = Target(Scope((Zone(frozenset({kind}), frozenset({town})),)), towns)
    return list(asyncio.run(one.discover(target, OpenDoor())).leads)


def found(towns, kind: Kind, town: str, index: int = 0) -> list:
    return sold_by(site(towns, index), towns, kind, town)


# What is invented


@pytest.mark.parametrize("kind", SEARCHED)
@pytest.mark.parametrize("town", [NANTES, GUERET])
def test_every_invented_listing_is_believable(towns, kind, town):
    for index in range(80):
        made = Invented(kind, towns.get(town), index, OPENING, "a-site")
        stated = made.fields(OPENING)
        read = facts(Origin.FIELD, **stated)
        assert {fact.name for fact in read} == stated.keys(), "a reader would not believe the rest"
        assert 10_000 < made.price(OPENING) < 3_000_000
        assert made.title
        assert made.description.endswith("Annonce inventée pour la démonstration de Scout.")
        assert all(drawn(photo).startswith("data:image/svg+xml,") for photo in made.photos)


@pytest.mark.parametrize("kind", SEARCHED)
def test_any_town_and_any_kind_gets_listings(towns, kind):
    assert len(found(towns, kind, GUERET)) >= 3


def test_the_same_address_always_gives_the_same_listing(towns):
    leads = found(towns, Kind.HOUSE, NANTES)
    assert leads == found(towns, Kind.HOUSE, NANTES)
    for lead in leads:
        page = site(towns).read_page(Page(lead.url, ""))
        assert page == site(towns).read_page(Page(lead.url, ""))
        assert page.external_id == lead.external_id
        assert page.known.kind is Kind.HOUSE


def test_two_sites_sell_a_few_of_the_same_homes_in_their_own_words(towns):
    first, second = (
        {lead.external_id: lead.url for lead in found(towns, Kind.HOUSE, NANTES, index)}
        for index in (0, 1)
    )
    both = first.keys() & second.keys()
    assert 0 < len(both) < len(first) / 2
    for home in both:
        one = site(towns, 0).read_page(Page(first[home], ""))
        other = site(towns, 1).read_page(Page(second[home], ""))
        assert one.source != other.source
        assert one.known.living_area == other.known.living_area
        assert one.photos == other.photos
        assert abs(one.known.price - other.known.price) <= 0.09 * one.known.price
    texts = {(first[home], second[home]) for home in both}
    assert any(
        site(towns, 0).read_page(Page(a, "")).description
        != site(towns, 1).read_page(Page(b, "")).description
        for a, b in texts
    )


@pytest.mark.parametrize("town", [NANTES, GUERET, AJACCIO])
@pytest.mark.parametrize("kind", SEARCHED)
def test_an_agency_has_homes_of_its_own(towns, kind, town):
    networks = {lead.external_id for index in (0, 1) for lead in found(towns, kind, town, index)}
    agencies = shops(towns, town)
    assert [one.info.label for one in agencies] == list(AGENCIES)
    seen: Counter[str] = Counter()
    for one in agencies:
        sold = {lead.external_id for lead in sold_by(one, towns, kind, town)}
        assert sold - networks, "nothing that a network does not have"
        seen.update(sold - networks)
        for lead in sold_by(one, towns, kind, town):
            assert lead.known.city == towns.get(town).name
            assert one.read_page(Page(lead.url, "")).external_id == lead.external_id
    assert set(seen.values()) == {1}, "two agencies have the same exclusive home"


def test_an_agency_only_sells_in_its_town(towns):
    both = shops(towns, NANTES, GUERET)
    assert {one.info.key.rpartition("-")[2] for one in both} == {"44109.example", "23096.example"}
    for one in both:
        sold = [bool(sold_by(one, towns, Kind.HOUSE, town)) for town in (NANTES, GUERET)]
        assert sorted(sold) == [False, True]


def test_no_town_no_agency(towns):
    assert offices((), towns) == ()
    assert offices(("99999",), towns) == ()


@pytest.mark.parametrize("town", [NANTES, GUERET])
@pytest.mark.parametrize("kind", [Kind.HOUSE, Kind.APARTMENT])
def test_new_homes_arrive_while_the_user_looks(towns, kind, town):
    """It is what Scout is for: its demonstration has to show it."""
    center = towns.get(town)
    around = towns.within(center.latitude, center.longitude, 15)
    zone = Zone(frozenset({kind}), frozenset(town.insee for town in around))

    def online(minutes: int) -> int:
        clock = FakeClock(OPENING + timedelta(minutes=minutes))
        sites = [Network(*one, clock, OPENING, towns) for one in SITES[:2]]
        target = Target(Scope((zone,)), towns)
        return sum(len(asyncio.run(one.discover(target, OpenDoor())).leads) for one in sites)

    assert online(0) < online(6) < online(20)


def test_an_address_from_elsewhere_is_no_listing(towns):
    assert site(towns).read_address("https://agence-exemple.example/annonces.xml") is None
    assert (
        site(towns).read_address("https://agence-exemple.example/vente/house/x-44000/99999-1")
        is None
    )


# What the user finds


@pytest.fixture(scope="module")
def store(towns, tmp_path_factory):
    store = Store.open(tmp_path_factory.mktemp("demo") / "scout.db")
    Stage(store, OPENING, towns).play_the_past()
    return store


def test_every_page_has_something_to_show(store):
    (search,) = store.searches.all(active_only=True)
    assert search.problems() == []
    drawers = {tab: store.board.inbox(search.id, tab) for tab in Tab}
    assert min(drawers[Tab.NEW].counts.values()) >= 5
    assert drawers[Tab.DISCARDED].refusals
    tracked = store.board.decided(KEPT_CHOICES)
    assert len(tracked) == 4
    shown = [
        listing for drawer in drawers.values() for e in drawer.estates for listing in e.listings
    ]
    assert any(len(listing.prices) > 1 for listing in shown), "no price has dropped"
    states = {state.info.key: state.status for state in store.sources.all()}
    assert states == {
        "demo-exemple": SourceStatus.WORKING,
        "demo-temoin": SourceStatus.WORKING,
        "demo-refus": SourceStatus.PAUSED,
    }


def _home(listing) -> str:
    """Whoever sells it, and even when it was put back under another number."""
    town, kind, number = listing.external_id.rsplit("-", 2)
    return f"{town}-{kind}-{int(number) % AGAIN}"


def test_a_home_sold_by_several_is_shown_once(store):
    """Whether the rules saw it by themselves, or left it to Claude."""
    homes = store.board.for_sale()
    joined = [listings for listings in homes if len(listings) > 1]
    assert len(joined) >= 8
    for listings in joined:
        online = [listing.source for listing in listings if listing.withdrawn_at is None]
        assert len(set(online)) == len(online)
        assert len({_home(listing) for listing in listings}) == 1, "two homes in one"
    sellers = {listing.source for listings in joined for listing in listings}
    assert sellers > {"demo-exemple", "demo-temoin"}, "no agency sells what a network does"
    apart = Counter(_home(listings[0]) for listings in homes)
    assert len(joined) > 3 * sum(count > 1 for count in apart.values()), "too many left apart"


def test_the_agencies_near_the_search_have_been_looked_at(store):
    agencies = store.agencies.all()
    assert {one.state.info.label: one.look.standing for one in agencies} == AGENCIES
    assert {one.look.standing for one in agencies} == set(Standing) - {Standing.NEW}
    clauses = [one.look.clause for one in agencies if one.look.standing is Standing.CONDITIONS]
    assert None in clauses, "one without a notice"
    assert any(clause and "robot" in clause for clause in clauses)
    read = [one for one in agencies if one.look.standing is Standing.READ]
    assert {one.state.status for one in read} == {SourceStatus.WORKING}
    assert all(one.town for one in agencies)


def test_the_public_services_have_spoken_of_what_is_to_be_sorted(store, towns):
    (search,) = store.searches.all(active_only=True)
    homes = [
        estate.whole.known
        for tab in (Tab.NEW, Tab.STOCK)
        for estate in store.board.inbox(search.id, tab).estates
    ]
    known = store.public.about(homes, search.trips, towns)
    assert len(known.reaches) == len(search.trips) == 2
    assert {place_of(home, towns) for home in homes} == known.dangers.keys()
    compared = [market_of(home, towns, known.sales) for home in homes]
    gaps = [one.gap for one in compared if isinstance(one, Market)]
    assert len(gaps) > len(homes) / 2
    assert -0.3 < median(gaps) < 0.2, "nobody would believe such prices"
    times = [
        ride_of(home, towns, trip, known.reaches[address_of(trip)])
        for home in homes
        for trip in search.trips
    ]
    assert len({one.minutes for one in times}) > 4
    assert {bool(one.margin) for one in times} == {True, False}, "one agency tells the street"
    asked = [one.url for one in store.requests.latest(500) if one.site in set(Service)]
    assert asked and all(url.split("/")[2].endswith(".example") for url in asked)


@pytest.mark.parametrize("by", TravelMode)
def test_the_longer_the_trip_the_farther_one_comes_from(towns, by):
    trip = Trip("Travail", Place("Guéret", 46.1694, 1.8717), by)
    (service,) = (one for one in SERVICES if one.service is Service.TRIPS)
    said = {one: service._say(one, towns).answer for one in questions(trip).values()}
    assert said == {one: service._say(one, towns).answer for one in said}, "never twice the same"
    reach = reaches([trip], {one: Outline.of(points) for one, points in said.items()})
    minutes = reach[address_of(trip)].minutes
    for north, east in ((1, 0), (0, 1), (-1, 0), (0, -1), (1, 1)):
        way = [
            minutes(trip.to.latitude + north * far, trip.to.longitude + east * far)
            for far in (step / 200 for step in range(40))
        ]
        known = [one for one in way if one is not None]
        assert way[: len(known)] == known == sorted(known)
        assert known[0] == MINUTES[0]
        assert len(set(known)) > 2


@pytest.mark.parametrize("blank", [False, True])
def test_the_loop_lives_as_long_as_the_dashboard(monkeypatch, blank):
    seen = {}

    def serve(home, settings, say, *, open_browser, demo, brain):
        store = Store.existing(home.database)
        give_up = time.monotonic() + 20
        while not (snapshot := store.loop.read()):
            assert time.monotonic() < give_up
            time.sleep(0.02)
        seen["home"], seen["status"] = home, snapshot.status
        seen["searches"] = len(store.searches.all())
        seen["port"], seen["demo"], seen["brain"] = settings.dashboard.port, demo, brain

    monkeypatch.setattr("scout.dashboard.app.serve", serve)
    said = []
    demo.run(said.append, blank=blank)
    assert seen["status"] is LoopStatus.RUNNING
    assert seen["searches"] == (0 if blank else 1)
    assert seen["port"] != 5757
    assert seen["demo"] is drawn
    assert isinstance(seen["brain"], StandIn), "the real Claude would be asked"
    assert "inventés" in said[0]
    assert not seen["home"].root.exists()
    assert not [thread for thread in threading.enumerate() if thread.name == "loop"]


def test_the_loop_stops_where_the_page_says(store, towns):
    """The page announces the pause: the invented gauge has to keep the promise."""
    clock = FakeClock(OPENING)
    store.limits.choose(five_hour_max_percent=30)
    loop = Stage(store, OPENING, towns).loop(Settings(), clock)

    async def scenario() -> None:
        running = asyncio.create_task(loop.run())
        async with asyncio.timeout(20):
            while not ((said := store.loop.read()) and said.gauge):  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        loop.request_stop()
        await running
        assert said.pause_reason is PauseReason.FIVE_HOUR_LIMIT
        assert (said.gauge.five_hour.percent, said.stops_at) == (34, 30)

    asyncio.run(scenario())


def test_a_day_goes_by_before_the_last_pass():
    _, the_day_before, just_before = EARLIER
    assert the_day_before - just_before > timedelta(days=1), "nothing was followed"


# Prices that went down


def test_an_agency_puts_a_home_back_for_less(towns):
    """Its first listing is gone before the second one comes, a day before the demonstration."""
    homes = [Invented(Kind.HOUSE, towns.get(NANTES), n, OPENING, "a-site") for n in range(0, 90, 3)]
    back = [(one, replace(one, index=one.index + AGAIN)) for one in homes if one.comes_back]
    assert 3 < len(back) < len(homes) / 2
    for one, again in back:
        assert one.withdrawn_at < again.published_at < OPENING
        assert again.price(OPENING) < one.price(one.withdrawn_at) - LEAST
        assert again.external_id != one.external_id
        assert again.photos == one.photos
        assert again.fields(OPENING)["living_area"] == one.fields(OPENING)["living_area"]


def test_the_page_of_a_home_that_is_gone_says_so(towns):
    network = site(towns)
    of = (towns.get(NANTES), OPENING, network.info.key)
    homes = (Invented(Kind.HOUSE, of[0], n, *of[1:]) for n in range(90))
    gone = next(one for one in homes if one.comes_back)
    with pytest.raises(SoldError):
        network.read_page(Page(network._address(gone), ""))


def test_the_demonstration_shows_every_kind_of_drop(store):
    lowered, total = store.drops.lowered(50)
    assert {one.drop.cause for one in lowered} == set(Cause)
    assert store.drops.news() == total == len(lowered)
    (doubt,) = store.drops.maybe_back()
    assert doubt.reasons
    decisions = [store.decisions.get(one.home) for one in lowered]
    assert sum(one is not None and one.is_for_its_price for one in decisions) == 1
