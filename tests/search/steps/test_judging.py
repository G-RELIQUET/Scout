"""Every property held against the searches of the user, in their latest form."""

import asyncio
import threading

import pytest

from scout.core.criteria import Between, Criterion, Level
from scout.core.verdict import Outcome
from scout.search.steps import judge_again, judging
from scout.store.database import Database
from tests.fakes import START
from tests.search.steps.world import AT_MOST_TWO_DAYS_OLD, DAY, NANTES_AND_REZE, World, judge

KEPT, DISCARDED = {1: Outcome.KEPT}, {1: Outcome.DISCARDED}


def at_most(price: int) -> Criterion:
    return Criterion("price", Level.REQUIRED, Between(maximum=price))


@pytest.fixture
def read(world, site) -> World:
    """Five listings whose pages were read, from 100 000 to 500 000 €."""
    for number in range(1, 6):
        site.sell(f"A{number}", price=number * 100_000)
    world.collect()
    world.asked.clear()
    return world


def test_a_modified_search_is_applied_without_opening_a_page(read):
    assert [read.outcomes(f"A{n}") for n in range(1, 6)] == [KEPT] * 3 + [DISCARDED] * 2
    read.search(at_most(150_000), id=1)
    assert asyncio.run(judge_again(read.kit)) == 2
    assert [read.outcomes(f"A{n}") for n in range(1, 6)] == [KEPT] + [DISCARDED] * 4
    assert asyncio.run(judge_again(read.kit)) == 0
    assert read.asked == []


def test_the_age_of_a_listing_changes_by_itself(read):
    read.search(AT_MOST_TWO_DAYS_OLD, id=1)
    asyncio.run(judge_again(read.kit))
    assert read.outcomes("A1") == KEPT
    read.clock.computer_sleeps(3 * DAY)
    asyncio.run(judge_again(read.kit))
    assert read.outcomes("A1") == DISCARDED


def test_only_active_searches_and_listings_online_are_looked_at(read):
    read.search(at_most(150_000))
    read.search(at_most(150_000), active=False)
    read.store.listings.withdraw([read.listing("A5").id], START)
    judged = []
    read.judge = lambda search, listing, *rest: (
        judged.append((search.id, listing.external_id)) or judge(search, listing, *rest)
    )
    asyncio.run(judge_again(read.kit))
    assert judged == [(search, f"A{n}") for search in (1, 2) for n in range(1, 5)]
    assert read.outcomes("A2") == {1: Outcome.KEPT, 2: Outcome.DISCARDED}


def test_a_listing_outside_the_zone_of_a_search_has_no_verdict(world, site):
    world.search(NANTES_AND_REZE, id=1)
    site.sell("A1")
    site.sell("around", place="reze-44400")
    world.collect()
    assert (world.outcomes("A1"), world.outcomes("around")) == (KEPT, KEPT)
    world.search(id=1)
    judged = []
    world.judge = lambda search, listing, *rest: (
        judged.append(listing.external_id) or judge(search, listing, *rest)
    )
    asyncio.run(judge_again(world.kit))
    assert (world.outcomes("A1"), world.outcomes("around")) == (KEPT, {})
    assert judged == ["A1"]


def test_a_page_that_names_an_unknown_place_does_not_make_its_listing_vanish(world, site):
    site.sell("A1", city="Quartier des Fleurs", postcode="99999")
    world.collect()
    assert world.listing("A1").known.city == "Quartier des Fleurs"
    assert world.outcomes("A1") == KEPT


def test_a_listing_that_can_not_be_judged_is_to_check_and_stops_nobody(read, caplog):
    def breaks_on_one(search, listing, *rest):
        if listing.external_id == "A5":
            raise KeyError("odd")
        return judge(search, listing, *rest)

    read.judge = breaks_on_one
    read.search(at_most(150_000), id=1)
    asyncio.run(judge_again(read.kit))
    assert [read.outcomes(f"A{n}") for n in range(1, 5)] == [KEPT] + [DISCARDED] * 3
    (verdict,) = read.store.matches.of(read.listing("A5").property_id).values()
    assert verdict.outcome is Outcome.TO_CHECK
    assert "price" in [one.key for one in verdict.judgments]
    assert all("défaut de Scout" in one.reason for one in verdict.judgments)
    assert caplog.records[0].exc_info[0] is KeyError


def test_a_search_changed_between_two_batches_counts_for_the_next(read, monkeypatch):
    monkeypatch.setattr(judging, "_BATCH", 2)
    judged = []

    def judge_and_change(search, listing, towns, now):
        if not judged:
            read.search(at_most(150_000), id=1)
        judged.append((listing.external_id, search.get("price").setting.maximum))
        return judge(search, listing, towns, now)

    read.judge = judge_and_change
    asyncio.run(judge_again(read.kit))
    old, new = 350_000, 150_000
    assert judged == [("A1", old), ("A2", old), ("A3", new), ("A4", new), ("A5", new)]


def test_the_latest_search_wins_when_two_judges_cross(read):
    """A page is being judged when the user lowers the price, and everything is judged again."""
    begun, go_on = threading.Event(), threading.Event()

    def slow_judge(*given):
        if threading.current_thread() is first:
            begun.set()
            go_on.wait(5)
        return judge(*given)

    read.judge = slow_judge
    home = read.listing("A2").property_id
    first = threading.Thread(target=judging.judge_property, args=(read.kit, home))
    second = threading.Thread(target=lambda: asyncio.run(judge_again(read.kit)))
    first.start()
    assert begun.wait(5)
    read.search(at_most(150_000), id=1)
    second.start()
    second.join(0.2)  # without waiting for its turn, it would end here
    go_on.set()
    first.join(5)
    second.join(5)
    assert read.outcomes("A2") == DISCARDED


def test_a_property_is_judged_from_the_first_of_its_listings_online(read):
    """Grouping comes with milestone 6. The database already allows it."""
    cheap, dear = read.listing("A1"), read.listing("A5")
    with Database(read.path).write() as connection:
        both = (cheap.property_id, dear.id)
        connection.execute("UPDATE listings SET property_id = ? WHERE id = ?", both)
    outcomes = []
    for withdrawn in ([], [cheap.id], [dear.id]):
        read.store.listings.withdraw(withdrawn, START)
        judging.judge_property(read.kit, cheap.property_id)
        outcomes.append(read.outcomes("A1"))
    assert outcomes == [KEPT, DISCARDED, DISCARDED]  # nobody speaks any more: left as it is
