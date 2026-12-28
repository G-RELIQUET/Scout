"""Which listings are about the same home, and what becomes of the choices of the user."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from itertools import pairwise

import pytest

from scout.core.decision import KEPT_CHOICES, Choice, Decision
from scout.core.errors import SortedAlreadyError
from scout.core.listing import Channel, Fact, Origin
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.state import SourceInfo, Texts
from scout.core.verdict import Outcome, Verdict
from scout.store import Store
from scout.store.board import Tab
from scout.store.homes import Apart
from tests.fakes import START, a_listing, a_search

DAY = timedelta(days=1)
SAME = Comparison(Likeness.SAME, ("même terrain de 812 m²",))
UNSURE = Comparison(Likeness.UNSURE)
UNLIKELY = Comparison(Likeness.UNLIKELY)
DIFFERENT = Comparison(Likeness.DIFFERENT, ("pas le même étage",))
RULES, CLAUDE, USER = Judge
KEPT = Verdict(Outcome.KEPT, ())
VISIT = Decision(choice=Choice.VISIT_PLANNED, note="Mardi", decided_at=START)
REFUSED = Decision(choice=Choice.DISCARDED, decided_at=START)
NANTES, REZE = "44109", "44143"


@pytest.fixture
def store(tmp_path):
    return Store.open(tmp_path / "scout.db")


@pytest.fixture
def add(store):
    """A listing of its own home. Returns it as it is stored."""

    def save(number, source="exemple", *, opened=True, now=START, stock=False, **fields):
        options = {
            "source": source,
            "external_id": f"A{number}",
            "url": f"https://{source}.example/{number}",
            "description": fields.pop("description", f"Maison numéro {number}."),
        }
        values = {"price": 300_000, "living_area": 112, "land_area": 812} | fields
        draft = a_listing(options=options, **values)
        return store.listings.save(draft, now, whole_page=opened, starting_stock=stock).listing

    return save


@pytest.fixture
def one(add):
    return add(1, "orpi")


@pytest.fixture
def other(add):
    return add(2, "safti")


@pytest.fixture
def search_id(store):
    return store.searches.save(a_search(), START).id


def home_of(store, listing):
    return store.listings.get(listing.id).property_id


def together(store, *listings):
    return len({home_of(store, one) for one in listings}) == 1


def pairs(store):
    with closing(sqlite3.connect(store.listings._database.path)) as connection:
        return connection.execute("SELECT likeness, judge, tries FROM pairs").fetchall()


# --- Put together -----------------------------------------------------------------


def test_the_same_home_has_one_property(store, one, other):
    assert store.homes.settle(one, other, SAME, RULES, START) == {one.property_id}
    estate = store.board.estate(one.property_id)
    assert {x.id for x in estate.listings} == {one.id, other.id}
    assert estate.joined[other.id] == estate.joined[one.id]
    assert estate.joined[other.id].reasons == SAME.reasons


def test_an_old_link_leads_to_the_home(store, one, other):
    store.homes.settle(other, one, SAME, RULES, START)
    assert store.board.estate(other.property_id) == store.board.estate(one.property_id)
    assert store.board.estate(other.property_id).id == one.property_id


def test_what_is_decided_on_an_old_page_goes_to_the_home(store, one, other):
    store.homes.settle(one, other, SAME, RULES, START)
    assert store.decisions.save(other.property_id, VISIT) == one.property_id
    assert store.decisions.get(one.property_id) == VISIT == store.decisions.get(other.property_id)


def test_an_old_page_never_touches_a_choice_that_it_does_not_show(store, one, other):
    store.decisions.save(one.property_id, VISIT)
    store.homes.settle(one, other, SAME, RULES, START)
    with pytest.raises(SortedAlreadyError, match="« visite prévue »"):
        store.decisions.save(other.property_id, REFUSED)
    with pytest.raises(SortedAlreadyError):
        store.decisions.delete(other.property_id)
    assert store.decisions.get(one.property_id) == VISIT
    store.decisions.delete(one.property_id)
    store.decisions.delete(other.property_id)  # nothing to undo any more
    assert store.decisions.save(other.property_id, REFUSED) == one.property_id


def test_the_home_that_the_user_sorted_stays(store, one, other, search_id):
    """« Nothing the loop does may change or delete a choice »."""
    store.decisions.save(other.property_id, VISIT)
    store.matches.save(search_id, {one.property_id: KEPT, other.property_id: KEPT}, START)
    assert store.homes.settle(one, other, SAME, RULES, START) == {other.property_id}
    assert store.board.estate(one.property_id).decision == VISIT
    assert store.matches.of(one.property_id) == {}, "the empty property has no verdict left"
    assert store.board.inbox(search_id, Tab.NEW).total == 0, "sorted once is enough"


def test_two_homes_that_the_user_sorted_stay_apart(store, one, other):
    store.decisions.save(one.property_id, VISIT)
    store.decisions.save(other.property_id, REFUSED)
    for judge in Judge:
        assert store.homes.settle(one, other, SAME, judge, START) == set()
    assert store.decisions.get(one.property_id) == VISIT
    assert store.decisions.get(other.property_id) == REFUSED


def test_a_third_listing_joins_the_two_others(store, add, one, other):
    last = add(3, "iad")
    store.homes.settle(other, last, SAME, RULES, START)
    assert store.homes.settle(last, one, SAME, RULES, START) == {one.property_id}
    assert together(store, one, other, last)
    assert store.board.estate(last.property_id).id == one.property_id


@pytest.mark.parametrize("judge", [CLAUDE, USER])
def test_what_somebody_told_apart_never_meets_through_a_third(store, add, one, other, judge):
    last = add(3, "iad")
    store.homes.settle(one, other, DIFFERENT, judge, START)
    store.homes.settle(one, last, SAME, RULES, START)
    assert store.homes.settle(last, other, SAME, RULES, START) == set()
    assert together(store, one, last) and not together(store, one, other)


# --- Told apart -------------------------------------------------------------------


def test_a_doubt_leaves_them_apart(store, one, other):
    assert store.homes.settle(one, other, UNSURE, RULES, START) == set()
    assert not together(store, one, other)


def test_what_never_looked_alike_leaves_no_trace(store, one, other):
    store.homes.settle(one, other, DIFFERENT, RULES, START)
    assert pairs(store) == []
    store.homes.settle(one, other, UNSURE, RULES, START)
    store.homes.settle(one, other, DIFFERENT, RULES, START)
    assert pairs(store) == [], "Claude has nothing left to tell"


@pytest.mark.parametrize("judge", [RULES, CLAUDE])
def test_a_fact_found_since_takes_them_apart(store, one, other, search_id, judge):
    store.homes.settle(one, other, SAME, judge, START)
    store.matches.save(search_id, {one.property_id: KEPT}, START)
    moved = store.homes.settle(one, other, DIFFERENT, RULES, START)
    assert moved == {one.property_id, other.property_id}
    assert (home_of(store, one), home_of(store, other)) == (one.property_id, other.property_id)
    assert store.board.inbox(search_id, Tab.NEW).total == 2, "both are shown at once"


def test_the_last_to_have_come_leaves_whoever_is_held(store, one, other):
    store.homes.settle(one, other, SAME, RULES, START)
    store.homes.settle(other, one, DIFFERENT, RULES, START)
    assert (home_of(store, one), home_of(store, other)) == (one.property_id, other.property_id)


@pytest.mark.parametrize(
    ("first", "then", "expected"),
    [
        ((SAME, CLAUDE), (UNSURE, RULES), "same"),
        ((DIFFERENT, CLAUDE), (SAME, RULES), "different"),
        ((UNSURE, CLAUDE), (SAME, RULES), "same"),  # a fact found since proves it
        ((UNSURE, CLAUDE), (UNSURE, RULES), "unsure"),
        ((DIFFERENT, USER), (SAME, CLAUDE), "different"),
        ((SAME, USER), (DIFFERENT, CLAUDE), "same"),
        ((SAME, USER), (DIFFERENT, RULES), "same"),
        ((UNSURE, RULES), (SAME, CLAUDE), "same"),
    ],
)
def test_who_has_the_last_word(store, one, other, first, then, expected):
    store.homes.settle(one, other, *first, START)
    store.homes.settle(other, one, *then, START)
    [(likeness, judge, _)] = pairs(store)
    assert likeness == expected
    assert together(store, one, other) is (expected == "same")
    if first[0] is UNSURE and then[0] is UNSURE:
        assert judge == CLAUDE, "it would be asked again at every change"


@pytest.mark.parametrize("judge", [RULES, CLAUDE])
def test_nothing_against_it_is_not_a_reason_to_doubt_whoever_knows_better(store, one, other, judge):
    store.homes.settle(one, other, SAME, judge, START)
    moved = store.homes.settle(one, other, UNLIKELY, RULES, START)
    assert together(store, one, other) is (judge is CLAUDE)
    assert moved == (set() if judge is CLAUDE else {one.property_id, other.property_id})


def test_a_doubt_that_is_gone_leaves_no_trace(store, one, other):
    store.homes.settle(one, other, UNSURE, RULES, START)
    store.homes.settle(one, other, UNLIKELY, RULES, START)
    assert pairs(store) == []


@pytest.fixture
def row(store, add):
    """Four listings of one home. Each one goes with the next: nothing else links them."""
    listings = [add(number, f"agence-{number}") for number in range(4)]
    for one, other in pairwise(listings):
        store.homes.settle(one, other, SAME, RULES, START)
    return listings


def test_a_listing_stays_as_long_as_another_one_links_it(store, row):
    a, b, c, _ = row
    assert store.homes.settle(a, c, UNLIKELY, RULES, START) == set(), "both go with the second"
    store.homes.settle(a, c, SAME, RULES, START)
    assert store.homes.settle(b, c, UNLIKELY, RULES, START) == set(), "both go with the first"
    assert together(store, *row)


@pytest.mark.parametrize("found", [UNLIKELY, DIFFERENT])
@pytest.mark.parametrize("last_first", [False, True])
def test_a_listing_leaves_with_those_that_it_alone_links(store, row, found, last_first):
    """The home keeps its first listing, and the choice of the user."""
    a, b, c, d = row
    store.decisions.save(a.property_id, VISIT)
    pair = (c, b) if last_first else (b, c)
    assert store.homes.settle(*pair, found, RULES, START) == {a.property_id, c.property_id}
    assert together(store, a, b) and together(store, c, d) and not together(store, b, c)
    assert home_of(store, a) == a.property_id
    assert store.decisions.get(a.property_id) == VISIT
    assert store.decisions.get(c.property_id) is None


def test_a_doubt_links_nothing(store, add, one, other):
    """Claude could not tell the two last ones. They were only there through the first."""
    third = add(3, "iad")
    for x in (other, third):
        store.homes.settle(one, x, SAME, RULES, START)
    store.homes.settle(other, third, UNSURE, CLAUDE, START)
    store.homes.settle(one, third, UNLIKELY, RULES, START)
    assert together(store, one, other) and not together(store, one, third)


def test_what_sets_two_listings_apart_does_it_whatever_links_them(store, row):
    """Both go with the second one. The one that comes from elsewhere leaves, and it stays."""
    a, b, c, d = row
    assert store.homes.settle(c, a, DIFFERENT, RULES, START) == {a.property_id, c.property_id}
    assert together(store, a, b) and together(store, c, d) and not together(store, a, c)


@pytest.mark.parametrize("last_first", [False, True])
def test_once_the_first_listing_has_left_the_oldest_one_keeps_the_home(store, row, last_first):
    """With its address, and the choice that the user made on what was left."""
    a, b, c, d = row
    home = a.property_id
    store.homes.separate(a.id, home, START)
    store.decisions.save(home, VISIT)
    pair = (d, c) if last_first else (c, d)
    store.homes.settle(*pair, DIFFERENT, RULES, START)
    assert home_of(store, b) == home_of(store, c) == home != home_of(store, d)
    assert store.decisions.get(home) == VISIT


def test_the_listing_that_the_user_sorted_keeps_the_home_whoever_else_leaves(
    store, add, one, other
):
    """An older one has joined it since. It does not take its place."""
    third, home = add(3, "iad"), other.property_id
    store.decisions.save(home, VISIT)
    store.homes.settle(one, other, SAME, RULES, START)
    store.homes.settle(other, third, SAME, RULES, START)
    store.homes.separate(third.id, home, START)
    store.homes.settle(one, other, DIFFERENT, RULES, START)
    assert home_of(store, other) == home != home_of(store, one)


def test_the_address_of_a_home_follows_those_that_stayed(store, add, one, other):
    """Not the listing that it was made for: the user took that one away."""
    third = add(3, "iad")
    address = other.property_id
    store.homes.settle(other, third, SAME, RULES, START)
    alone = store.homes.separate(other.id, address, START)
    store.homes.settle(one, third, SAME, RULES, START)
    assert store.board.estate(address).id == one.property_id == home_of(store, third)
    assert home_of(store, other) == alone


# --- « Séparer » ------------------------------------------------------------------


def test_the_user_separates_two_homes_for_ever(store, one, other, search_id):
    store.homes.settle(one, other, SAME, RULES, START)
    store.matches.save(search_id, {one.property_id: KEPT}, START)
    store.decisions.save(one.property_id, VISIT)
    assert store.homes.separate(other.id, one.property_id, START) == other.property_id
    assert store.decisions.get(one.property_id) == VISIT
    assert store.decisions.get(other.property_id) is None
    assert [x.id for x in store.board.inbox(search_id, Tab.NEW).estates] == [other.property_id]
    for judge in (RULES, CLAUDE):
        assert store.homes.settle(one, other, SAME, judge, START) == set()
    assert not together(store, one, other)


def test_the_first_listing_of_a_home_may_be_the_one_that_leaves(store, one, other):
    store.homes.settle(one, other, SAME, RULES, START)
    alone = store.homes.separate(one.id, one.property_id, START)
    assert alone not in (one.property_id, other.property_id)
    assert store.board.estate(alone).listings[0].id == one.id
    assert store.board.estate(other.property_id).listings[0].id == other.id
    # And comes back to its own as soon as nobody else is there.
    assert store.homes.put_back(one.id, one.property_id, START)
    store.homes.separate(other.id, one.property_id, START)
    assert home_of(store, other) == other.property_id


def test_one_of_three_leaves_the_two_others_together(store, add, one, other):
    last = add(3, "iad")
    for x in (other, last):
        store.homes.settle(one, x, SAME, RULES, START)
    assert store.homes.separate(other.id, one.property_id, START) == other.property_id
    assert together(store, one, last)
    store.homes.settle(other, last, SAME, RULES, START)
    assert not together(store, other, last), "it was told apart from both"


def test_nothing_brings_back_the_one_that_the_user_took_apart(store, add, one, other):
    """Not through any of those that it was with."""
    third = add(3, "iad")
    store.homes.settle(one, other, SAME, RULES, START)
    store.homes.settle(one, third, SAME, RULES, START)
    store.homes.separate(third.id, one.property_id, START)
    for mate in (one, other):
        for judge in (RULES, CLAUDE):
            store.homes.settle(mate, third, SAME, judge, START)
            assert not together(store, mate, third)
    assert together(store, one, other)
    store.homes.separate(other.id, one.property_id, START)
    store.homes.settle(other, third, SAME, CLAUDE, START)
    assert not together(store, other, third), "told apart from each of them"


def test_a_home_alone_has_nothing_to_separate(store, one):
    assert store.homes.separate(one.id, one.property_id, START) is None
    assert store.homes.separate(999, one.property_id, START) is None


def test_a_separation_is_taken_back(store, one, other):
    store.homes.settle(one, other, SAME, RULES, START)
    store.homes.separate(other.id, one.property_id, START)
    assert store.homes.put_back(other.id, one.property_id, START)
    assert store.homes.put_back(other.id, one.property_id, START), "twice is no trouble"
    assert store.board.estate(one.property_id).joined[other.id].judge is USER
    store.homes.settle(one, other, DIFFERENT, CLAUDE, START)
    assert together(store, one, other)


def test_what_rules_set_apart_does_not_keep_the_user_from_taking_it_back(store, add, one, other):
    """Meanwhile, a third listing has joined the one that was separated."""
    third = add(3, "iad")
    store.homes.settle(one, other, SAME, RULES, START)
    store.homes.separate(other.id, one.property_id, START)
    store.homes.settle(other, third, SAME, RULES, START)
    store.homes.settle(one, third, DIFFERENT, CLAUDE, START)
    assert store.homes.put_back(other.id, one.property_id, START)
    assert together(store, one, other, third)
    store.homes.settle(one, third, DIFFERENT, CLAUDE, START)
    assert together(store, one, other), "the user said so"
    assert not together(store, one, third), "of that one, they said nothing"


def test_it_goes_back_to_its_home_wherever_that_one_is_now(store, add, one, other):
    """Meanwhile, the home was found to be the one of an older listing: the page that the user
    looks at still has its former address."""
    home, third = other.property_id, add(3, "iad")
    store.homes.settle(other, third, SAME, RULES, START)
    store.homes.separate(third.id, home, START)
    store.homes.settle(one, other, SAME, RULES, START)
    assert home_of(store, other) == one.property_id
    assert store.homes.put_back(third.id, home, START) == one.property_id
    assert together(store, one, other, third)


def test_a_choice_made_since_is_not_dropped_to_take_it_back(store, one, other):
    store.homes.settle(one, other, SAME, RULES, START)
    store.decisions.save(one.property_id, VISIT)
    store.homes.separate(other.id, one.property_id, START)
    store.decisions.save(other.property_id, REFUSED)
    assert not store.homes.put_back(other.id, one.property_id, START)
    assert store.decisions.get(other.property_id) == REFUSED
    assert pairs(store) == [(Likeness.DIFFERENT, USER, 0)], "nothing was taken back"
    assert not store.homes.put_back(999, one.property_id, START)
    assert not store.homes.put_back(other.id, 999, START)


def test_each_home_remembers_those_that_the_user_took_away(store, add, one, other):
    """The one that left may have been joined by others since. They are not named."""
    third, joined = add(3, "iad"), add(4, "foncia")
    for x in (other, third):
        store.homes.settle(one, x, SAME, RULES, START)
    assert store.homes.taken_apart(one.property_id) == []
    alone = store.homes.separate(third.id, one.property_id, START)
    store.homes.settle(third, joined, SAME, RULES, START)
    assert together(store, third, joined)
    assert store.homes.taken_apart(one.property_id) == [Apart(alone, {third.id: "iad"})]
    here = {one.id: one.source, other.id: other.source}
    assert store.homes.taken_apart(alone) == [Apart(one.property_id, here)]


def test_what_rules_and_claude_tell_apart_is_not_the_doing_of_the_user(store, add, one, other):
    third = add(3, "iad")
    store.homes.settle(one, other, DIFFERENT, CLAUDE, START)
    store.homes.settle(one, third, UNSURE, RULES, START)
    assert store.homes.taken_apart(one.property_id) == []


@pytest.mark.parametrize("from_the_other", [False, True])
def test_what_was_taken_apart_is_put_back_from_either_page(store, add, one, other, from_the_other):
    """And neither rules nor Claude have a word to say, whichever of its listings they look at."""
    third = add(3, "iad")
    for x in (other, third):
        store.homes.settle(one, x, SAME, RULES, START)
    alone = store.homes.separate(third.id, one.property_id, START)
    here, there = (alone, one.id) if from_the_other else (one.property_id, third.id)
    assert store.homes.put_back(there, here, START) == one.property_id
    assert together(store, one, other, third)
    for home in (one.property_id, alone):
        assert store.homes.taken_apart(home) == []
    for mate in (one, other):
        for judge in (RULES, CLAUDE):
            store.homes.settle(mate, third, DIFFERENT, judge, START)
            assert together(store, one, other, third)
    store.homes.settle(one, other, DIFFERENT, CLAUDE, START)
    assert not together(store, one, other)
    assert store.homes.taken_apart(home_of(store, other)) == [], "the user has nothing against it"


@pytest.mark.parametrize("leaves", [False, True])
def test_a_sentence_is_kept_for_the_listings_that_it_is_about(store, one, other, search_id, leaves):
    """Claude takes its time: before it answers, one may join the home, or leave it."""
    home = one.property_id
    store.matches.save(search_id, {home: KEPT}, START)
    if leaves:
        store.homes.settle(one, other, SAME, RULES, START)
    before = store.board.estate(home).listings
    if leaves:
        store.homes.separate(other.id, home, START)
    else:
        store.homes.settle(one, other, SAME, RULES, START)
    assert not store.matches.weighed(search_id, before, (), "Deux maisons.", START)
    now = store.board.estate(home).listings
    assert store.matches.weighed(search_id, now, (), "Une maison.", START)
    assert store.matches.of(home)[search_id].summary == "Une maison."


def test_claude_speaks_again_of_both_homes(store, one, other, search_id):
    """Its sentence came from the texts of both."""
    store.homes.settle(one, other, SAME, RULES, START)
    store.matches.save(search_id, {one.property_id: KEPT}, START)
    listings = store.board.estate(one.property_id).listings
    assert store.matches.weighed(search_id, listings, (), "Une maison avec un puits.", START)
    store.homes.separate(other.id, one.property_id, START)
    for home in (one.property_id, other.property_id):
        assert store.matches.of(home)[search_id].summary is None


# --- What is held against what ----------------------------------------------------


def test_a_listing_is_compared_once_until_it_changes(store, add, one):
    assert store.homes.to_compare(9) == [one]
    store.homes.compared(one, {NANTES}, START)
    add(1, "orpi", now=START + DAY)
    assert store.homes.to_compare(9) == [], "the same page, one day later"
    add(1, "orpi", now=START + DAY, price=290_000)
    assert [x.id for x in store.homes.to_compare(9)] == [one.id]


def test_what_claude_reads_makes_it_worth_comparing_again(store, one):
    store.homes.compared(one, {NANTES}, START)
    store.listings.read(one, [], START)
    assert store.homes.to_compare(9) == []
    store.listings.read(one, [Fact("year_built", 1998, Origin.TEXT, "de 1998")], START)
    assert [x.id for x in store.homes.to_compare(9)] == [one.id]


def test_two_listings_shown_together_are_linked_or_a_third_one_links_them(store, add, one, other):
    third = add(3, "iad")
    store.homes.settle(one, other, SAME, RULES, START)
    store.homes.settle(other, third, SAME, RULES, START)
    assert home_of(store, one) == home_of(store, third)
    assert store.homes.are_linked(one, other)
    assert store.homes.are_linked(third, other)
    assert not store.homes.are_linked(one, third)


@pytest.mark.parametrize("leaves", ["withdraw", "close"])
def test_a_listing_gone_makes_room_for_those_that_its_site_has_added_since(store, add, leaves):
    """One of them may be the same home under a new number."""
    gone, beside = add(1, "orpi"), add(2, "orpi")
    since, elsewhere = add(3, "orpi", now=START + DAY), add(4, "safti", now=START + DAY)
    store.listings.still_online([beside.id], START + DAY)
    for listing in (gone, beside, since, elsewhere):
        store.homes.compared(listing, [NANTES], START + DAY)
    if leaves == "withdraw":
        store.listings.withdraw(iter([gone.id]), START + 2 * DAY)
    else:
        store.listings.close(gone.id, START + 2 * DAY)
    assert [listing.id for listing in store.homes.to_compare(9)] == [since.id]


def test_a_listing_back_after_it_had_gone_is_compared_again(store, one):
    store.homes.compared(one, [NANTES], START)
    store.listings.still_online([one.id], START + DAY)
    assert store.homes.to_compare(9) == []
    store.listings.withdraw([one.id], START + 2 * DAY)
    assert store.homes.to_compare(9) == []
    store.listings.still_online([one.id], START + 3 * DAY)
    assert [listing.id for listing in store.homes.to_compare(9)] == [one.id]


def test_only_a_page_that_was_read_is_compared(store, add, one):
    add(3, opened=False)
    sold = add(4)
    store.listings.close(sold.id, START)
    assert store.homes.to_compare(9) == [one]
    assert store.homes.to_compare(0) == []


def alike(store, listing, here=(NANTES,), around=()):
    """All those of this test are in Nantes, unless it said otherwise."""
    for x in store.homes.to_compare(99):
        store.homes.compared(x, {NANTES}, START)
    return [x.id for x in store.homes.alike(listing, here, around)]


@pytest.mark.parametrize(
    ("fields", "is_alike"),
    [
        ({}, True),
        ({"price": 324_000, "living_area": 118}, True),  # other fees, another way to measure
        ({"price": 352_000}, True),
        ({"price": 256_000}, True),
        ({"price": 354_000}, False),
        ({"price": 254_000}, False),
        ({"living_area": 131}, True),
        ({"living_area": 96}, True),
        ({"living_area": 132}, False),
        ({"living_area": 95}, False),
        ({"living_area": None}, True),  # it doesn't say: nothing to hold against it
        ({"price": None}, False),
        ({"opened": False}, False),
    ],
)
def test_only_what_looks_alike_is_worth_a_look(store, add, one, fields, is_alike):
    """The smaller figure is at least 85 % of the larger one, whichever of the two says it."""
    other = add(2, "safti", **fields)
    assert alike(store, one) == ([other.id] if is_alike else [])
    assert alike(store, other) == ([one.id] if is_alike or not other.opened_at else [])


def test_only_the_same_town_is_worth_a_look(store, one, other):
    store.homes.compared(other, {REZE}, START)
    assert alike(store, one) == []
    assert alike(store, one, here=(NANTES, REZE)) == [other.id], "it may be in both"
    store.homes.compared(other, {NANTES, REZE}, START)
    assert alike(store, one) == [other.id]
    store.homes.compared(other, {REZE}, START)
    assert alike(store, one) == [], "its page said more"
    assert alike(store, one, here=()) == [], "nobody knows where this one is"


@pytest.mark.parametrize(("land_area", "is_alike"), [(812, True), (813, False), (None, False)])
def test_the_next_town_is_worth_a_look_for_the_same_plot(store, add, one, land_area, is_alike):
    other = add(2, "safti", land_area=land_area)
    store.homes.compared(other, {REZE}, START)
    assert alike(store, one, around=(REZE,)) == ([other.id] if is_alike else [])


def test_a_plot_of_the_size_of_a_home_is_no_clue(store, add):
    one, other = add(1, land_area=112), add(2, "safti", land_area=None)
    store.homes.compared(other, {REZE}, START)
    assert alike(store, one, around=(REZE,)) == []


def test_a_plot_goes_by_its_own_area(store, add):
    plots = [add(area, kind="land", living_area=None, land_area=area) for area in (800, 810, 1200)]
    assert alike(store, plots[0]) == [plots[1].id]


def test_a_former_price_counts(store, add, one):
    """An agency lowers its price days before the next one."""
    add(2, "safti", price=360_000)
    lowered = add(2, "safti", price=310_000, now=START + DAY)
    dear = add(3, "iad", price=360_000)
    assert alike(store, one) == [lowered.id]
    assert alike(store, dear) == [lowered.id]


def test_a_listing_taken_down_is_looked_at_too(store, one, other):
    store.homes.compared(other, {NANTES}, START)
    store.listings.withdraw([other.id], START)
    assert alike(store, one) == [other.id]


def test_a_home_back_on_sale_waits_for_its_page(store, add, one, other):
    """Its site lists it again after a sale: what Scout knows of it is out of date."""
    store.homes.compared(other, {NANTES}, START)
    store.listings.close(other.id, START)
    assert alike(store, one) == [other.id]
    store.listings.still_online([other.id], START + 8 * DAY)
    back = store.listings.get(other.id)
    assert (back.withdrawn_at, back.opened_at) == (None, None)
    assert alike(store, one) == []


def test_the_listings_of_its_own_home_are_not_looked_for(store, one, other):
    store.homes.settle(one, other, SAME, RULES, START)
    assert alike(store, store.listings.get(one.id)) == []


def test_what_rules_thought_is_forgotten_before_they_look_again(store, add, one, other):
    third, fourth = add(3, "iad"), add(4, "foncia")
    store.homes.settle(one, other, SAME, RULES, START)
    store.homes.settle(third, one, UNSURE, RULES, START)
    store.homes.settle(one, fourth, UNSURE, CLAUDE, START)
    store.homes.settle(third, fourth, UNSURE, RULES, START)
    store.homes.forget(store.listings.get(one.id))
    held = [("same", RULES), ("unsure", CLAUDE), ("unsure", RULES)]
    assert sorted(row[:2] for row in pairs(store)) == held
    store.homes.forget(store.listings.get(third.id))
    assert sorted(row[:2] for row in pairs(store)) == held[:2]


# --- Doubts, for Claude -----------------------------------------------------------


@pytest.fixture
def doubt(store, one, other, search_id):
    """Both read by Claude, and kept by the search."""
    store.sources.register(
        SourceInfo(key=key, label=key, home=f"https://{key}.example", kinds=frozenset())
        for key in ("orpi", "safti")
    )
    for x in (one, other):
        store.listings.read(x, [], START)
        store.matches.save(search_id, {x.property_id: KEPT}, START)
    store.homes.settle(one, other, UNSURE, RULES, START)
    return one, other


def asked(store):
    return [(one.id, other.id) for one, other in store.homes.doubts(9)]


def test_claude_is_asked_about_a_doubt(store, doubt):
    one, other = doubt
    assert asked(store) == [(one.id, other.id)]
    assert store.waits_for_claude()
    store.homes.settle(one, other, UNSURE, CLAUDE, START)
    assert asked(store) == [], "it could not tell: asking again would not help"


def test_the_most_promising_doubt_comes_first(store, add, doubt, search_id):
    """Then the others, before asking again about one that got no answer."""
    one, other = doubt
    third = add(3, "orpi")
    store.listings.read(third, [], START)
    store.matches.save(search_id, {third.property_id: KEPT}, START)
    store.homes.settle(one, third, replace(UNSURE, odds=3.5), RULES, START)
    store.homes.settle(other, third, replace(UNSURE, odds=0.5), RULES, START)
    assert asked(store) == [(one.id, third.id), (other.id, third.id), (one.id, other.id)]
    store.homes.not_compared(one.id, third.id)
    assert asked(store) == [(other.id, third.id), (one.id, other.id), (one.id, third.id)]


@pytest.mark.parametrize(
    "why",
    [
        "withdrawn",
        "unread",
        "reserved",
        "discarded",
        "paused",
        "both sorted",
        "in vain",
        "same home",
        "same home as a third",
    ],
)
def test_claude_is_not_asked_for_nothing(store, add, doubt, search_id, why):
    one, other = doubt
    match why:
        case "withdrawn":
            store.listings.withdraw([one.id], START)
        case "unread":
            changed = a_listing(
                options={"source": "orpi", "external_id": "A1", "description": "Autre texte."}
            )
            store.listings.save(changed, START, whole_page=True)
            store.homes.settle(one, other, UNSURE, RULES, START)
        case "reserved":
            store.sources.lets("orpi", Texts.NOT_BY_AI)
        case "discarded":
            out = Verdict(Outcome.DISCARDED, ())
            store.matches.save(search_id, {one.property_id: out}, START)
        case "paused":
            store.searches.save(a_search(id=search_id, active=False), START)
        case "both sorted":
            store.decisions.save(one.property_id, VISIT)
            store.decisions.save(other.property_id, REFUSED)
        case "in vain":
            for _ in range(3):
                store.homes.not_compared(other.id, one.id)
        case "same home":
            store.homes.settle(one, other, SAME, USER, START)
        case "same home as a third":
            third = add(3, "iad")
            for x in (one, other):
                store.homes.settle(x, third, SAME, RULES, START)
    assert asked(store) == []


@pytest.mark.parametrize("choice", KEPT_CHOICES)
def test_a_home_that_the_user_keeps_is_worth_the_question(store, doubt, choice):
    """The other listing of it would be sorted again."""
    one, other = doubt
    store.decisions.save(one.property_id, Decision(choice=choice, decided_at=START))
    assert asked(store) == [(one.id, other.id)]
    assert store.homes.settle(one, other, SAME, CLAUDE, START) == {one.property_id}


@pytest.mark.parametrize("choice", [Choice.DISCARDED, Choice.GIVEN_UP])
def test_claude_alone_puts_nothing_behind_a_home_that_the_user_no_longer_wants(
    store, doubt, choice
):
    """If it were wrong, nobody would ever see that listing."""
    one, other = doubt
    store.decisions.save(one.property_id, Decision(choice=choice, decided_at=START))
    assert asked(store) == []
    assert store.homes.settle(one, other, SAME, CLAUDE, START) == set(), "it was answering"
    assert not together(store, one, other)
    store.decisions.delete(one.property_id)
    assert asked(store) == [(one.id, other.id)], "the user changed their mind"


def test_a_doubt_between_two_sorted_homes_is_back_when_one_is_to_sort_again(store, doubt):
    one, other = doubt
    for each in doubt:
        store.decisions.save(each.property_id, VISIT)
    assert store.homes.settle(one, other, SAME, CLAUDE, START) == set(), "it was answering"
    store.decisions.delete(other.property_id)
    assert asked(store) == [(one.id, other.id)]


def test_what_rules_recognise_follows_the_choice_of_the_user(store, one, other):
    """They have proofs, and show them."""
    store.decisions.save(other.property_id, REFUSED)
    assert store.homes.settle(one, other, SAME, RULES, START) == {other.property_id}


def test_the_doubts_are_found_without_trying_every_pair(store, add, doubt, search_id, monkeypatch):
    """The loop looks for them every ten seconds, among thousands of listings."""
    connect, steps = sqlite3.connect, []

    def counted(*where, **options):
        connection = connect(*where, **options)
        connection.set_progress_handler(lambda: steps.append(1), 100)
        return connection

    def effort(listings):
        for number in listings:
            listing = add(number, "orpi")
            store.listings.read(listing, [], START)
            store.matches.save(search_id, {listing.property_id: KEPT}, START)
        steps.clear()
        with monkeypatch.context() as patch:
            patch.setattr(sqlite3, "connect", counted)
            assert len(asked(store)) == 1
        return len(steps)

    few, many = effort(range(10, 60)), effort(range(60, 210))
    assert many < 6 * few, "four times as many listings"


def test_an_updated_scout_asks_once_more(store, doubt):
    one, other = doubt
    for _ in range(4):
        store.homes.not_compared(one.id, other.id)
    store.matches.one_more_try()
    assert len(asked(store)) == 1
    store.homes.not_compared(one.id, other.id)
    assert asked(store) == []


def test_a_new_text_is_a_new_question(store, add, doubt):
    one, other = doubt
    store.homes.settle(one, other, DIFFERENT, CLAUDE, START)
    add(1, "orpi", description="Maison entièrement décrite.")
    assert pairs(store) == []


@pytest.mark.parametrize(("found", "judge"), [(SAME, CLAUDE), (DIFFERENT, USER)])
def test_a_new_text_does_not_undo_what_was_settled(store, add, doubt, found, judge):
    one, other = doubt
    store.homes.settle(one, other, found, judge, START)
    add(1, "orpi", description="Maison entièrement décrite.")
    assert [(likeness, by) for likeness, by, _ in pairs(store)] == [(found.likeness, judge)]


# --- What the pages show ----------------------------------------------------------


def test_the_cheapest_comes_first(store, add, one):
    cheap = add(2, "safti", price=290_000)
    store.homes.settle(one, cheap, SAME, RULES, START)
    estate = store.board.estate(one.property_id)
    assert [x.id for x in estate.listings] == [cheap.id, one.id]
    assert estate.whole.known.price == 290_000


def test_one_more_agency_does_not_make_a_home_new(store, add, search_id):
    old, new = add(1, stock=True), add(2, now=START + 3 * DAY)
    recent = add(3, now=START + DAY)
    store.homes.settle(old, new, SAME, RULES, START)
    store.matches.save(search_id, {x.property_id: KEPT for x in (old, recent)}, START)
    stock, news = (store.board.inbox(search_id, tab) for tab in (Tab.STOCK, Tab.NEW))
    assert [x.id for x in stock.estates] == [old.property_id]
    assert [x.id for x in news.estates] == [recent.property_id]
    assert store.board.estate(old.property_id).tab(search_id) is Tab.STOCK


def test_a_home_arrives_with_its_first_listing(store, add, search_id):
    first, recent = add(1), add(2, now=START + DAY)
    late = add(3, now=START + 2 * DAY)
    store.homes.settle(first, late, SAME, RULES, START)
    store.matches.save(search_id, {x.property_id: KEPT for x in (first, recent)}, START)
    estates = store.board.inbox(search_id, Tab.NEW).estates
    assert [x.id for x in estates] == [recent.property_id, first.property_id]


def test_a_home_is_sold_once_no_listing_is_left(store, one, other, search_id):
    store.homes.settle(one, other, SAME, RULES, START)
    store.matches.save(search_id, {one.property_id: KEPT}, START)
    store.listings.withdraw([one.id], START)
    estate = store.board.estate(one.property_id)
    assert (estate.tab(search_id), estate.listings[0].id) == (Tab.NEW, other.id)
    store.listings.withdraw([other.id], START)
    assert store.board.estate(one.property_id).tab(search_id) is None


def test_homes_for_sale_come_whole(store, add, one, other):
    last = add(3)
    store.homes.settle(one, other, SAME, RULES, START)
    homes = store.board.for_sale()
    assert [[x.id for x in listings] for listings in homes] == [[one.id, other.id], [last.id]]
    assert store.board.for_sale(limit=1) == homes[:1]
    assert store.board.for_sale(after=one.property_id) == homes[1:]


def test_a_home_is_not_given_up_while_one_of_its_texts_is_not(store, one, other, search_id):
    store.homes.settle(one, other, SAME, RULES, START)
    home = one.property_id
    store.matches.save(search_id, {home: KEPT}, START)
    for _ in range(3):
        store.listings.not_read([one.id])
    assert store.matches.given_up(search_id, [home]) == set()
    for _ in range(3):
        store.listings.not_read([other.id])
    assert store.matches.given_up(search_id, [home]) == {home}


@pytest.mark.parametrize("channel", Channel)
def test_a_listing_is_held_against_the_others_once_all_is_known_of_it(store, add, one, channel):
    """An address says too little, and the page is to come. An alert is all that Scout will have."""
    store.homes.compared(one, {NANTES}, START)
    draft = a_listing(options={"channel": channel, "url": None}, price=300_000, living_area=112)
    bare = store.listings.save(draft, START).listing
    by_mail = [bare] if channel is Channel.MAIL else []
    assert store.homes.to_compare(9) == by_mail
    store.homes.compared(bare, {NANTES}, START)
    assert store.homes.alike(one, {NANTES}, {NANTES}) == by_mail
