"""The same home on several sites: put together, set apart again, and what the user sees of it.

Two listings of this world are about the same home when their pages give the same year. When a
single one gives it, only Claude can tell. See ``world.compare``.
"""

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import replace
from functools import partial
from itertools import permutations

import pytest

from scout.core.criteria import Commune, Communes, Criterion, Level
from scout.core.decision import Choice, Decision, Refusal
from scout.core.errors import StoreError
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.state import RunReport
from scout.core.verdict import Outcome
from scout.search import group
from scout.search.steps import grouping
from scout.search.steps.grouping import find_home, group_the_rest, settle
from tests.fakes import NANTES, START
from tests.search.steps.world import (
    AT_LEAST_FOUR_ROOMS,
    DAY,
    HOUR,
    NANTES_AND_REZE,
    REZE,
    Site,
    World,
)
from tests.search.test_group import ONE_TEXT

SAME = Comparison(Likeness.SAME, ("même véranda",))
UNSURE, UNLIKELY = Comparison(Likeness.UNSURE), Comparison(Likeness.UNLIKELY)
APART = Comparison(Likeness.DIFFERENT)


SITES = {"A": "un", "B": "deux", "C": "trois"}
"""Where a listing is for sale: its name begins with this letter."""


@pytest.fixture
def town(tmp_path) -> World:
    """Three sites that sell homes of Nantes."""
    return World.open(tmp_path / "scout.db", *map(Site, SITES.values()))


def sell(world: World, site: int, name: str, year: int | None = 1998, **states) -> None:
    states |= {"year_built": year} if year else {}
    world.sites[site].sell(name, **states).description = "Maison de ville."


def say(world: World, **found: Comparison) -> None:
    """What rules find of each pair: « A1_B1=SAME ». Of the others, that they are two homes."""

    def compare(*both):
        return found.get("_".join(sorted(one.external_id for one in both)), APART)

    world.compare = compare


def read(world: World, *names: str) -> None:
    """Claude reads these, and finds nothing that their pages don't say."""
    for name in names:
        listing = world.listing(name, SITES[name[0]])
        find_home(world.kit, world.store.listings.read(listing, [], world.clock.now()))


def homes(world: World) -> list[str]:
    """The listings of each home that is shown: « A1 B1 »."""
    shown = world.store.board.for_sale()
    return sorted(" ".join(sorted(one.external_id for one in home)) for home in shown)


def test_the_same_home_on_two_sites_is_shown_once(town):
    sell(town, 0, "A1", price=310_000)
    sell(town, 1, "B1", price=299_000)
    sell(town, 1, "B2", 2004)
    assert town.collect() == RunReport(found=3, opened=3, joined=1)
    assert homes(town) == ["A1 B1", "B2"]
    listings = town.store.board.estate(town.listing("A1", "un").property_id).listings
    assert [one.external_id for one in listings] == ["B1", "A1"], "the cheapest speaks for it"


def test_a_home_is_judged_on_all_that_its_listings_say(town):
    town.search(AT_LEAST_FOUR_ROOMS, id=1)
    sell(town, 0, "A1", price=299_000)
    town.collect()
    assert town.outcomes("A1", "un") == {1: Outcome.TO_CHECK}
    sell(town, 1, "B1", price=310_000, rooms=5)
    town.collect(after=HOUR)
    assert town.outcomes("A1", "un") == {1: Outcome.KEPT}


def test_a_home_that_the_user_has_sorted_is_not_shown_again(town):
    sell(town, 0, "A1")
    town.collect()
    home = town.listing("A1", "un").property_id
    refusal = Decision(choice=Choice.DISCARDED, decided_at=START, reason=Refusal.PLACE)
    town.store.decisions.save(home, refusal)
    sell(town, 1, "B1")
    assert town.collect(after=DAY).joined == 1
    assert town.store.board.estate(home).decision == refusal
    assert town.listing("B1", "deux").property_id == home


def test_two_doubtful_listings_stay_apart(town):
    sell(town, 0, "A1")
    sell(town, 1, "B1", None)
    assert town.collect().joined == 0
    assert homes(town) == ["A1", "B1"]


def test_a_home_is_found_as_soon_as_its_page_is_read(town):
    """A pass takes its time, and the user may be sorting what it has already brought."""
    for name in ("A1", "A2", "A3"):
        sell(town, 0, name)
    seen = []
    town.on_page = lambda name: seen.append(
        sorted(len(home) for home in town.store.board.for_sale())
    )
    town.collect()
    assert seen == [[1, 1, 1], [1, 1, 1], [1, 2]], "before the third page is even asked for"


def test_homes_of_two_towns_are_never_compared(town):
    town.search(NANTES_AND_REZE, id=1)
    sell(town, 0, "A1")
    sell(town, 1, "B1", place="reze-44400")
    assert town.collect() == RunReport(found=2, opened=2)
    assert homes(town) == ["A1", "B1"]


ANCENIS = Commune("44003", "Ancenis-Saint-Géréon", "44150")  # 35 km away


@pytest.mark.parametrize(
    ("place", "land_area", "found"),
    [
        ("reze-44400", 812, ["A1 B1"]),
        ("reze-44400", 813, ["A1", "B1"]),
        ("ancenis-saint-gereon-44150", 812, ["A1", "B1"]),
    ],
)
def test_the_same_plot_in_the_next_town_may_be_the_same_home(town, place, land_area, found):
    """To be found, an agent lists a home under the next town too."""
    towns = Criterion("cities", Level.REQUIRED, Communes((NANTES, REZE, ANCENIS)))
    town.search(towns, id=1)
    sell(town, 0, "A1", land_area=812)
    sell(town, 1, "B1", place=place, land_area=land_area)
    town.collect()
    assert homes(town) == found


@pytest.mark.parametrize("former", [0, 1])
def test_a_former_town_is_a_part_of_the_one_it_joined(town, former):
    """One listing says where the home was, and the other one where it is. In any order."""
    town.search(Criterion("cities", Level.REQUIRED, Communes((ANCENIS,))), id=1)
    for site, name in ((0, "A1"), (1, "B1")):
        place = "saint-gereon-44150" if site == former else "ancenis-saint-gereon-44150"
        sell(town, site, name, place=place)
        town.collect(after=HOUR)
    assert homes(town) == ["A1 B1"]


def test_a_listing_leaves_a_home_that_it_no_longer_looks_like(town):
    """Its page was wrong at first, or the agency gives its number to another home."""
    sell(town, 0, "A1")
    sell(town, 1, "B1")
    town.collect()
    sell(town, 1, "B1", 2004)
    town.search(AT_LEAST_FOUR_ROOMS, id=1)
    assert town.collect(after=DAY + HOUR).joined == 0
    assert homes(town) == ["A1", "B1"]
    assert town.outcomes("B1", "deux") == {1: Outcome.TO_CHECK}, "each one has its verdicts"


def test_a_listing_may_leave_a_home_for_another_one(town):
    sell(town, 0, "A1")
    sell(town, 0, "A2", 2004)
    sell(town, 1, "B1")
    town.collect()
    assert homes(town) == ["A1 B1", "A2"]
    sell(town, 1, "B1", 2004)
    assert town.collect(after=DAY + HOUR).joined == 1
    assert homes(town) == ["A1", "A2 B1"]


def test_a_listing_that_leaves_is_not_compared_with_itself(town):
    """It is no longer in the home where it was when its page was read."""
    sell(town, 0, "A1")
    sell(town, 1, "B1")
    town.collect()
    sell(town, 1, "B1", 2004)
    compared, usual = [], town.compare

    def compare(*both):
        compared.append(both[0].id != both[1].id)
        return usual(*both)

    town.compare = compare
    town.collect(after=DAY + HOUR)
    assert homes(town) == ["A1", "B1"]
    assert compared and all(compared)


def test_a_home_takes_in_all_the_listings_that_wait_for_it(town):
    for site, name in enumerate(("A1", "B1")):
        sell(town, site, name, None)
    town.collect()
    assert homes(town) == ["A1", "B1"]
    for site, name in enumerate(("A1", "B1")):
        sell(town, site, name)
    town.collect(after=DAY + HOUR)
    assert homes(town) == ["A1 B1"]


def test_a_listing_joins_a_home_whole_or_not_at_all(town):
    """It looks like the first of its listings, and not like the second one."""
    said = {("A1", "B1"): SAME, ("A1", "B2"): SAME, ("B1", "B2"): APART}
    town.compare = lambda *both: said[tuple(sorted(one.external_id for one in both))]
    sell(town, 0, "A1")
    sell(town, 1, "B1")
    town.collect()
    assert homes(town) == ["A1 B1"]
    sell(town, 1, "B2")
    town.collect(after=HOUR)
    assert homes(town) == ["A1 B1", "B2"]


def test_a_listing_may_look_like_only_one_of_those_of_its_home(town):
    """Nothing brings the two others together, and nothing sets them apart either."""
    say(town, A1_B1=SAME, A1_C1=SAME, B1_C1=UNLIKELY)
    sell(town, 0, "A1")
    sell(town, 1, "B1")
    sell(town, 2, "C1")
    town.collect()
    assert homes(town) == ["A1 B1 C1"]
    sell(town, 2, "C1", rooms=5)
    town.collect(after=DAY + HOUR)
    assert homes(town) == ["A1 B1 C1"], "still linked by the first one"


@pytest.mark.parametrize("between", [UNLIKELY, UNSURE])
@pytest.mark.parametrize("order", list(permutations(("A1", "B1", "B2"))), ids=" ".join)
def test_two_homes_of_one_site_are_not_put_together_by_a_listing_of_another(town, order, between):
    """One would be hidden behind the other."""
    say(town, A1_B1=SAME, A1_B2=SAME, B1_B2=between)
    for name in order:
        sell(town, "AB".index(name[0]), name)
        town.collect(after=HOUR)
    first = min(order.index("B1"), order.index("B2"))
    assert homes(town) == (["A1 B1", "B2"] if order[first] == "B1" else ["A1 B2", "B1"])


def test_two_listings_of_a_big_site_may_be_of_one_home(tmp_path):
    """Two agencies sell it there. A third site shows that they are the same."""
    world = World.open(tmp_path / "scout.db", *map(Site, ("un", "leboncoin")))
    say(world, A1_B1=SAME, A1_B2=SAME, B1_B2=UNLIKELY)
    for site, name in ((1, "B1"), (1, "B2"), (0, "A1")):
        sell(world, site, name)
        world.collect(after=HOUR)
    assert homes(world) == ["A1 B1 B2"]


def test_of_two_homes_of_one_site_a_listing_joins_the_one_it_looks_like_the_most(town):
    say(town, A1_B1=replace(SAME, odds=6.0), A1_B2=replace(SAME, odds=9.0), B1_B2=UNLIKELY)
    sell(town, 1, "B1")
    sell(town, 1, "B2")
    town.collect()
    assert homes(town) == ["B1", "B2"]
    sell(town, 0, "A1")
    town.collect(after=HOUR)
    assert homes(town) == ["A1 B2", "B1"]


def listed_again(town: World, between: Comparison) -> None:
    """« deux » no longer lists B1, and lists B2: the site « un » has a listing like both."""
    say(town, A1_B1=SAME, A1_B2=SAME, B1_B2=between)
    sell(town, 0, "A1")
    sell(town, 1, "B1")
    town.collect()
    assert homes(town) == ["A1 B1"]
    del town.sites[1].adverts["B1"]
    sell(town, 1, "B2")
    town.collect(after=HOUR)


@pytest.mark.parametrize("between", [UNLIKELY, UNSURE])
def test_a_home_may_be_listed_again_under_another_number(town, between):
    """Once the first number is gone. A listing that a single list leaves out is not: it is often
    back in the next one, and two that are there together are two homes."""
    listed_again(town, between)
    assert homes(town) == ["A1 B1", "B2"]
    town.collect(after=HOUR)
    assert town.listing("B1", "deux").withdrawn_at is not None
    assert homes(town) == ["A1 B1 B2"]


@pytest.mark.parametrize("between", [UNLIKELY, UNSURE])
def test_one_that_is_back_beside_the_one_that_took_its_place_is_another_home(town, between):
    """Its site had left it out of two lists. Now one would be hidden behind the other."""
    listed_again(town, between)
    town.collect(after=HOUR)
    home = town.listing("A1", "un").property_id
    town.store.decisions.save(home, Decision(choice=Choice.TO_CONTACT, decided_at=START))
    sell(town, 1, "B1")
    town.collect(after=HOUR)
    assert homes(town) == ["A1 B1", "B2"]
    assert town.listing("B1", "deux").property_id == home, "the first that Scout knew stays"
    town.collect(after=HOUR)
    assert homes(town) == ["A1 B1", "B2"], "nothing moves any more"


def test_two_that_were_there_together_stay_two_homes_once_one_has_gone(town):
    say(town, A1_B1=replace(SAME, odds=6.0), A1_B2=replace(SAME, odds=9.0), B1_B2=UNLIKELY)
    sell(town, 1, "B1")
    sell(town, 1, "B2")
    town.collect()
    del town.sites[1].adverts["B1"]
    town.collect(after=HOUR)
    town.collect(after=HOUR)
    sell(town, 0, "A1")
    town.collect(after=HOUR)
    assert homes(town) == ["A1 B2"]


@pytest.mark.parametrize("names", [("B1", "B2"), ("A1", "B1", "C1")], ids=" ".join)
def test_what_claude_put_together_holds_when_a_price_changes(town, names):
    """Two of one site, then one with two that rules had put together. They could not tell the
    first time, and would not put it back."""
    say(town, A1_B1=SAME, B1_B2=UNSURE, A1_C1=UNSURE, B1_C1=UNSURE)
    for name in names:
        sell(town, "ABC".index(name[0]), name, price=300_000)
    town.collect()
    first, *_, last = (town.listing(name, SITES[name[0]]) for name in names)
    assert settle(town.kit, first, last, SAME)
    sell(town, "ABC".index(names[-1][0]), names[-1], price=295_000)
    town.collect(after=DAY + HOUR)
    assert homes(town) == [" ".join(names)]


@pytest.mark.parametrize("changed", ["B1", "C1"])
def test_the_last_to_have_come_is_the_one_that_leaves(town, changed):
    """Whichever of the two says something else by now."""
    say(town, A1_B1=SAME, A1_C1=SAME, B1_C1=UNLIKELY)
    for site, name in enumerate(("A1", "B1", "C1")):
        sell(town, site, name)
        town.collect(after=HOUR)  # one by one: sites answer in any order
    assert homes(town) == ["A1 B1 C1"]
    say(town, A1_B1=SAME, A1_C1=SAME)
    find_home(town.kit, town.listing(changed, SITES[changed[0]]))
    assert homes(town) == ["A1 B1", "C1"]


def test_the_same_text_for_two_houses_of_a_street_leaves_two_homes(town):
    """With the real rules. An agency sells both on its site and on that of its network."""
    town.compare = group.compare
    street = {"year_built": 2015, "energy_class": "C", "ghg_class": "C", "bedrooms": 3}
    small = {"price": 288_000, "living_area": 87, "land_area": 257, **street}
    large = {"price": 318_000, "living_area": 90, "land_area": 281, **street}
    for site, letter in enumerate("AB"):
        for name, facts, sun in ((f"{letter}1", small, "l'ouest"), (f"{letter}2", large, "sud")):
            text = f"{ONE_TEXT} Terrasse exposée plein {sun}."
            town.sites[site].sell(name, **facts).description = text
    town.collect()
    assert homes(town) == ["A1 B1", "A2 B2"]


def test_a_listing_that_looked_like_two_others_is_still_held_by_one(town):
    """What it has in common with each of them is kept, not only with the first."""
    say(town, A1_B1=SAME, A1_C1=SAME, B1_C1=SAME)
    for site, name in enumerate(("A1", "B1", "C1")):
        sell(town, site, name)
        town.collect(after=HOUR)
        town.store.listings.read(town.listing(name, SITES[name[0]]), [], START)
    say(town, A1_B1=SAME, A1_C1=UNLIKELY, B1_C1=SAME)
    find_home(town.kit, town.listing("A1", "un"))
    assert homes(town) == ["A1 B1 C1"]


@pytest.mark.parametrize("prices", [(299_000, 301_000), (301_000, 299_000)])
def test_a_listing_leaves_for_good_whatever_the_order_of_prices(town, prices):
    """One of the two others sets it apart. The other one would bring it back."""
    say(town, A1_B1=SAME, A1_B2=SAME, B1_B2=SAME)
    for site, name, price in zip((0, 1, 1), ("A1", "B1", "B2"), (*prices, 303_000), strict=True):
        sell(town, site, name, price=price)
        town.collect(after=HOUR)
    assert homes(town) == ["A1 B1 B2"]
    say(town, A1_B1=SAME, B1_B2=SAME)
    find_home(town.kit, town.listing("B2", "deux"))
    assert homes(town) == ["A1 B1", "B2"]


def test_what_brought_them_together_may_only_be_lost_for_a_while(town):
    """It came from a text that has just changed: Claude is about to read the new one."""
    say(town, A1_B1=SAME)
    sell(town, 0, "A1")
    sell(town, 1, "B1")
    town.collect()
    read(town, "A1", "B1")
    say(town, A1_B1=UNLIKELY)
    town.sites[1].adverts["B1"].description = "Maison de ville, avec un jardin."
    town.collect(after=DAY + HOUR)
    assert town.listing("B1", "deux").read_at is None
    assert homes(town) == ["A1 B1"], "it may say more"
    find_home(town.kit, town.listing("A1", "un"))
    assert homes(town) == ["A1 B1"], "the other one may"
    read(town, "B1")
    assert homes(town) == ["A1", "B1"]


def test_a_doubt_does_not_undo_what_is_together(town):
    say(town, A1_B1=SAME)
    sell(town, 0, "A1")
    sell(town, 1, "B1")
    town.collect()
    read(town, "A1", "B1")
    say(town, A1_B1=UNSURE)
    find_home(town.kit, town.listing("A1", "un"))
    listing = town.listing("B1", "deux")
    estate = town.store.board.estate(listing.property_id)
    assert len(estate.listings) == 2
    assert estate.joined[listing.id].reasons == SAME.reasons


def test_the_reasons_are_those_of_today(town):
    say(town, A1_B1=SAME)
    sell(town, 0, "A1")
    sell(town, 1, "B1")
    town.collect()
    say(town, A1_B1=Comparison(Likeness.SAME, ("même prix auparavant",)))
    sell(town, 1, "B1", price=290_000)
    town.collect(after=DAY + HOUR)
    listing = town.listing("B1", "deux")
    joined = town.store.board.estate(listing.property_id).joined
    assert joined[listing.id].reasons == ("même prix auparavant",)


def test_two_homes_are_put_together_whole_or_not_at_all(town):
    """What is new of A1 makes it look like B1. A2, that is shown with it, does not."""
    sell(town, 0, "A1")
    sell(town, 0, "A2")
    sell(town, 1, "B1", 2004)
    town.collect()
    assert homes(town) == ["A1 A2", "B1"]
    said = {("A1", "A2"): SAME, ("A1", "B1"): SAME, ("A2", "B1"): APART}
    town.compare = lambda *both: said[tuple(sorted(one.external_id for one in both))]
    sell(town, 0, "A1", rooms=5)
    town.collect(after=DAY + HOUR)
    assert homes(town) == ["A1 A2", "B1"]


@pytest.mark.parametrize("wrong", [ValueError("odd"), KeyError()])
def test_an_odd_listing_is_shown_alone(town, wrong):
    def compare(*both):
        raise wrong

    town.compare = compare
    sell(town, 0, "A1")
    sell(town, 1, "B1")
    assert town.collect() == RunReport(found=2, opened=2)
    assert town.outcomes("A1", "un") == town.outcomes("B1", "deux") == {1: Outcome.KEPT}
    assert town.store.homes.to_compare(9) == [], "and not looked at again at every pass"


def test_a_database_out_of_order_is_no_fault_of_a_listing(town, monkeypatch):
    def broken(*given):
        raise StoreError("Le disque est plein.")

    sell(town, 0, "A1")
    town.collect()
    listing = town.listing("A1", "un")
    monkeypatch.setattr(town.store.homes, "alike", broken)
    with pytest.raises(StoreError):
        find_home(town.kit, listing)


# --- What Scout knew before it could compare ---------------------------------------


@pytest.fixture
def old(town, monkeypatch) -> World:
    """Both sites were read by a Scout that compared nothing."""
    monkeypatch.setattr(grouping, "_hold", lambda kit, listing: (set(), False))
    for number in range(1, 4):
        sell(town, 0, f"A{number}", 1990 + number)
        sell(town, 1, f"B{number}", 1990 + number)
    monkeypatch.setattr("scout.search.steps.group_the_rest", lambda kit: asyncio.sleep(0, 0))
    town.collect()
    monkeypatch.undo()
    return town


def test_all_that_is_known_is_compared_once(old, monkeypatch):
    monkeypatch.setattr(grouping, "_BATCH", 2)
    assert len(homes(old)) == 6
    assert asyncio.run(group_the_rest(old.kit)) == 3
    assert len(homes(old)) == 3
    old.compare = lambda *both: pytest.fail("compared again")
    assert asyncio.run(group_the_rest(old.kit)) == 0


def test_two_passes_that_see_the_same_home_at_once_put_it_together(old, monkeypatch):
    """That of the networks, and that of the agencies: the second one has to find the first."""
    meeting, alike = threading.Barrier(2), old.store.homes.alike

    def slowly(*asked):
        found = alike(*asked)
        with suppress(threading.BrokenBarrierError):
            meeting.wait(0.3)  # for the other one, if nothing holds it back
        return found

    monkeypatch.setattr(old.store.homes, "alike", slowly)
    seen = old.listing("A1", "un"), old.listing("B1", "deux")
    with ThreadPoolExecutor() as pool:
        joined = list(pool.map(partial(find_home, old.kit), seen))
    assert sorted(joined) == [False, True]
    assert "A1 B1" in homes(old)


def test_the_end_of_a_pass_compares_the_rest(old):
    assert old.collect(after=HOUR) == RunReport(found=6, joined=3)


# --- What Claude says --------------------------------------------------------------


@pytest.fixture
def doubt(town) -> World:
    sell(town, 0, "A1")
    sell(town, 1, "B1", None)
    town.collect()
    return town


def both(world: World):
    return world.listing("A1", "un"), world.listing("B1", "deux")


def test_claude_puts_two_listings_together(doubt):
    doubt.search(AT_LEAST_FOUR_ROOMS, id=1)
    assert settle(doubt.kit, *both(doubt), SAME) is True
    assert homes(doubt) == ["A1 B1"]
    assert doubt.outcomes("A1", "un") == {1: Outcome.TO_CHECK}, "judged at once"


@pytest.mark.parametrize("found", [APART, Comparison(Likeness.UNSURE)])
def test_claude_keeps_two_listings_apart(doubt, found):
    assert settle(doubt.kit, *both(doubt), found) is False
    assert homes(doubt) == ["A1", "B1"]


def test_claude_sets_apart_what_was_put_together_meanwhile(doubt):
    one, other = both(doubt)
    doubt.store.homes.settle(one, other, SAME, Judge.RULES, START)
    assert settle(doubt.kit, one, other, APART) is False
    assert homes(doubt) == ["A1", "B1"]


def test_a_doubt_ends_when_a_page_says_more(doubt):
    for listing in both(doubt):
        doubt.store.listings.read(listing, [], START)
    assert len(doubt.store.homes.doubts(9)) == 1
    sell(doubt, 1, "B1", 2004)
    doubt.collect(after=DAY + HOUR)
    assert doubt.store.homes.doubts(9) == []


def test_claude_does_not_bring_together_what_rules_set_apart(doubt):
    """One of the two is shown with a third one, that is another home than the other."""
    sell(doubt, 0, "A2")
    doubt.collect(after=HOUR)
    assert homes(doubt) == ["A1 A2", "B1"]
    one, other = both(doubt)
    third = doubt.listing("A2", "un").id
    doubt.compare = lambda *pair: APART if {third, other.id} == {x.id for x in pair} else SAME
    assert settle(doubt.kit, one, other, SAME) is False
    assert homes(doubt) == ["A1 A2", "B1"]
    assert doubt.store.homes.doubts(9) == [], "and it is not asked again"


@pytest.mark.parametrize("best", ["A1", "B1"])
def test_a_doubt_between_two_homes_is_one_question(town, best):
    """Whatever the number of their listings: about the two that look the most alike."""
    odds = {name: replace(UNSURE, odds=3.0 if name == best else 1.0) for name in ("A1", "B1")}
    say(town, A1_B1=SAME, A1_C1=odds["A1"], B1_C1=odds["B1"])
    sell(town, 0, "A1")
    sell(town, 1, "B1", price=299_000)
    sell(town, 2, "C1")
    town.collect()
    read(town, "A1", "B1", "C1")
    assert homes(town) == ["A1 B1", "C1"]
    asked = [{one.external_id for one in both} for both in town.store.homes.doubts(9)]
    assert asked == [{best, "C1"}]


def test_a_question_whose_answer_would_change_nothing_is_not_asked(town):
    """« The same home » would put two homes of one site together, which is refused."""
    say(town, B1_B2=UNLIKELY)
    sell(town, 0, "A1")
    sell(town, 1, "B1")
    sell(town, 1, "B2")
    town.collect()
    read(town, "A1", "B1", "B2")
    say(town, A1_B1=SAME, A1_B2=replace(UNSURE, odds=9.0), B1_B2=UNLIKELY)
    find_home(town.kit, town.listing("A1", "un"))
    assert homes(town) == ["A1 B1", "B2"]
    assert town.store.homes.doubts(9) == []
    assert settle(town.kit, town.listing("A1", "un"), town.listing("B2", "deux"), SAME) is False
    assert homes(town) == ["A1 B1", "B2"]


def test_claude_may_put_together_two_listings_of_one_site(town):
    """Rules let nobody else do it for them: see above."""
    say(town, B1_B2=UNSURE)
    sell(town, 1, "B1")
    sell(town, 1, "B2")
    town.collect()
    read(town, "B1", "B2")
    (asked,) = town.store.homes.doubts(9)
    assert settle(town.kit, *asked, SAME)
    assert homes(town) == ["B1 B2"]


def test_a_question_that_has_no_object_any_more_is_not_asked(doubt):
    read(doubt, "A1", "B1")
    assert len(doubt.store.homes.doubts(9)) == 1
    sell(doubt, 1, "B1", None, price=200_000)
    doubt.collect(after=DAY + HOUR)
    read(doubt, "B1")
    assert doubt.store.homes.doubts(9) == [], "a price that far away is not even looked at"


def test_claude_is_not_undone_for_want_of_proof(doubt):
    """It has read both texts. Only what sets them apart speaks against it."""
    assert settle(doubt.kit, *both(doubt), SAME)
    say(doubt, A1_B1=UNLIKELY)
    read(doubt, "A1", "B1")
    assert homes(doubt) == ["A1 B1"]
    say(doubt, A1_B1=APART)
    read(doubt, "B1")
    assert homes(doubt) == ["A1", "B1"]


def test_what_the_user_set_apart_stays_apart(town):
    sell(town, 0, "A1")
    sell(town, 1, "B1")
    town.collect()
    one, other = both(town)
    town.store.homes.separate(other.id, one.property_id, START)
    sell(town, 1, "B1", price=290_000)
    assert town.collect(after=DAY + HOUR).joined == 0
    assert town.listing("B1", "deux").known.price == 290_000, "its page was read again"
    assert homes(town) == ["A1", "B1"]
    assert settle(town.kit, *both(town), SAME) is False
