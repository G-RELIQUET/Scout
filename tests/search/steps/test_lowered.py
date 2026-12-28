"""Prices that go down from one pass to the next, whatever the listing that says so."""

from datetime import timedelta

import pytest

from scout.core.criteria import Criterion, Level, Present
from scout.core.decision import Choice, Decision, Refusal
from scout.core.price_story import Cause
from scout.core.verdict import Finding
from scout.search import rules
from tests.search.steps.world import DAY, HOUR


def lowered(world):
    """What the user sees: the price before, the one now, and why Scout says so."""
    drops = [one.drop for one in world.store.drops.lowered(20)[0]]
    return [(drop.before, drop.price, drop.cause) for drop in drops]


def put_back(world, site, price: int, *, name="A2", year: int | None = 1998) -> None:
    """The agency takes its listing down, and publishes the same home under another number."""
    del site.adverts["A1"]
    states = {"year_built": year} if year else {}
    site.sell(name, price=price, **states)
    world.collect(after=DAY)
    world.collect(after=DAY)  # only then does Scout say that the first one is gone


@pytest.fixture
def one(world, site):
    """A home for sale at 320 000 €, found after Scout has started."""
    world.collect()
    site.sell("A1", price=320_000, year_built=1998)
    world.collect(after=HOUR)
    assert lowered(world) == []
    return world.listing("A1")


def test_a_price_that_goes_down_is_news(world, site, one):
    site.adverts["A1"].states["price"] = 299_000
    world.collect(after=DAY + HOUR)
    assert lowered(world) == [(320_000, 299_000, Cause.LOWERED)]
    assert world.store.drops.news() == 1
    world.collect(after=HOUR)
    assert world.store.drops.news() == 1


def test_the_same_home_put_back_for_less_is_news(world, site, one):
    put_back(world, site, 299_000)
    assert world.online() == {"A2"}
    assert lowered(world) == [(320_000, 299_000, Cause.RELISTED)]


def test_the_same_home_put_back_for_the_same_price_is_not(world, site, one):
    put_back(world, site, 320_000)
    assert lowered(world) == []


def test_a_home_that_only_looks_like_it_is_left_to_the_user(world, site, one):
    put_back(world, site, 299_000, year=None)
    assert lowered(world) == []
    (doubt,) = world.store.drops.maybe_back()
    assert (doubt.home, doubt.was) == (world.listing("A2").property_id, one.property_id)


def test_the_criterion_sees_a_home_put_back_for_less(world, site, one):
    world.judge = rules.judge
    search = world.search(Criterion("price_drop", Level.WISHED, Present()))
    put_back(world, site, 299_000)
    verdict = world.store.matches.of(world.listing("A2").property_id)[search]
    (said,) = [one for one in verdict.judgments if one.key == "price_drop"]
    assert said.finding is Finding.MET
    assert "320\u202f000" in said.reason


def test_a_home_found_too_dear_is_followed_and_comes_back(world, site, one):
    refused = Decision(choice=Choice.DISCARDED, decided_at=world.clock.now(), reason=Refusal.PRICE)
    world.store.decisions.save(one.property_id, refused)
    site.adverts["A1"].states["price"] = 299_000
    world.collect(after=6 * DAY)
    assert (world.asked, lowered(world)) == ([], [])
    world.collect(after=DAY + HOUR)
    assert world.asked == ["A1"]
    assert lowered(world) == [(320_000, 299_000, Cause.LOWERED)]


def test_a_home_refused_for_its_place_is_not_followed(world, site, one):
    refused = Decision(choice=Choice.DISCARDED, decided_at=world.clock.now(), reason=Refusal.PLACE)
    world.store.decisions.save(one.property_id, refused)
    site.adverts["A1"].states["price"] = 299_000
    world.collect(after=timedelta(days=8))
    assert (world.asked, lowered(world)) == ([], [])
