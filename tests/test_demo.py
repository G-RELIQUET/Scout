"""``scout demo``: the real Scout, except for the sites, the way to them and the gauge."""

import asyncio
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from scout import demo
from scout.core.decision import KEPT_CHOICES
from scout.core.geo import load_towns
from scout.core.listing import Kind, Origin
from scout.core.scope import Scope, Zone
from scout.core.state import LoopStatus, SourceStatus
from scout.demo_claude import StandIn
from scout.demo_photos import drawn
from scout.search.sources.base import Page, Target
from scout.search.sources.text import facts
from scout.store import Store
from scout.store.board import Tab
from tests.fakes import FakeClock

OPENING = datetime(2026, 12, 23, 17, 0, tzinfo=UTC)
NANTES, GUERET = "44109", "23096"
SEARCHED = [kind for kind in Kind if kind is not Kind.OTHER]


@pytest.fixture(scope="module")
def towns():
    return load_towns()


class OpenDoor:
    """A site that answers, without a journal."""

    async def file(self, url: str) -> bytes:
        return b""


def site(towns, index: int = 0) -> demo._Site:
    return demo._Site(*demo.SITES[index], FakeClock(OPENING), OPENING, towns)


def found(towns, kind: Kind, town: str, index: int = 0) -> list:
    target = Target(Scope((Zone(frozenset({kind}), frozenset({town})),)), towns)
    return list(asyncio.run(site(towns, index).discover(target, OpenDoor())).leads)


# What is invented


@pytest.mark.parametrize("kind", SEARCHED)
@pytest.mark.parametrize("town", [NANTES, GUERET])
def test_every_invented_listing_is_believable(towns, kind, town):
    for index in range(80):
        made = demo.Invented(kind, towns.get(town), index, OPENING)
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


def test_two_sites_never_show_the_same_listing(towns):
    first, second = (
        {lead.external_id for lead in found(towns, Kind.HOUSE, NANTES, index)} for index in (0, 1)
    )
    assert first
    assert second
    assert first.isdisjoint(second)


@pytest.mark.parametrize("town", [NANTES, GUERET])
@pytest.mark.parametrize("kind", [Kind.HOUSE, Kind.APARTMENT])
def test_new_homes_arrive_while_the_user_looks(towns, kind, town):
    """It is what Scout is for: its demonstration has to show it."""
    center = towns.get(town)
    around = towns.within(center.latitude, center.longitude, 15)
    zone = Zone(frozenset({kind}), frozenset(town.insee for town in around))

    def online(minutes: int) -> int:
        clock = FakeClock(OPENING + timedelta(minutes=minutes))
        sites = [demo._Site(*one, clock, OPENING, towns) for one in demo.SITES[:2]]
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


def test_every_page_has_something_to_show(tmp_path, towns):
    store = Store.open(tmp_path / "scout.db")
    demo.Stage(store, OPENING, towns).play_the_past()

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


def test_a_day_goes_by_before_the_last_pass():
    _, the_day_before, just_before = demo.EARLIER
    assert the_day_before - just_before > timedelta(days=1), "nothing was followed"
