"""Homes that cost less than before: which are kept, which matter, which are news."""

from datetime import timedelta

import pytest

from scout.core.decision import Choice, Decision, Refusal
from scout.core.home import lowered as fallen
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.price_story import Cause
from scout.core.verdict import Outcome, Verdict
from scout.store import Store
from scout.store.drops import MaybeBack
from tests.fakes import START, a_listing, a_search

DAY = timedelta(days=1)
LATER = START + 30 * DAY
SAME = Comparison(Likeness.SAME, ("même terrain de 812 m²",))
UNSURE = Comparison(Likeness.UNSURE, ("même terrain de 812 m²",), 0.4)


@pytest.fixture
def store(tmp_path):
    return Store.open(tmp_path / "scout.db")


@pytest.fixture
def search_id(store):
    return store.searches.save(a_search(), START).id


@pytest.fixture
def add(store, search_id):
    """A listing of its own home, that the search keeps. Again, for another price."""

    def save(number, price=300_000, *, now=START, source="exemple", stock=False, outcome="kept"):
        options = {
            "source": source,
            "external_id": f"A{number}",
            "url": f"https://{source}.example/{number}",
            "description": f"Maison numéro {number}.",
        }
        draft = a_listing(options=options, price=price, living_area=112, land_area=812)
        saved = store.listings.save(draft, now, whole_page=True, starting_stock=stock).listing
        verdict = Verdict(Outcome(outcome), ())
        store.matches.save(search_id, {saved.property_id: verdict}, now)
        return saved

    return save


def note(store, *homes, now=LATER):
    """What the loop does with each home that it judges."""
    every = [store.board.estate(home).listings for home in homes]
    return store.drops.note({tuple(one.id for one in each): fallen(each) for each in every}, now)


def lowered(store):
    return [(one.home, one.drop.before, one.drop.price) for one in store.drops.lowered(20)[0]]


@pytest.fixture
def home(store, add):
    """One home whose price went from 300 000 to 280 000 €."""
    add(1)
    found = add(1, 280_000, now=LATER).property_id
    assert note(store, found) == 1
    return found


def decide(store, home, choice, now, reason=None):
    store.decisions.save(home, Decision(choice=choice, decided_at=now, reason=reason))


def test_a_price_that_went_down_is_news_until_it_is_seen(store, home):
    (only,), total = store.drops.lowered(20)
    assert (total, only.home, only.is_new) == (1, home, True)
    assert (only.drop.before, only.drop.price, only.drop.at) == (300_000, 280_000, LATER)
    assert only.drop.cause is Cause.LOWERED
    assert store.drops.news() == 1
    store.drops.seen({home: LATER}, LATER)
    assert store.drops.news() == 0
    assert [one.is_new for one in store.drops.lowered(20)[0]] == [False]


def test_the_same_drop_is_not_news_twice(store, home):
    store.drops.seen({home: LATER}, LATER)
    assert note(store, home, now=LATER + DAY) == 0
    assert store.drops.news() == 0


def test_a_second_drop_is_news_again(store, add, home):
    store.drops.seen({home: LATER}, LATER)
    add(1, 270_000, now=LATER + 9 * DAY)
    assert note(store, home, now=LATER + 9 * DAY) == 1
    assert store.drops.news() == 1  # one home, whatever the number of its drops
    assert lowered(store) == [(home, 280_000, 270_000)]


def test_a_price_that_goes_up_for_a_day_is_not_news_when_it_is_back(store, add, home):
    store.drops.seen({home: LATER}, LATER)
    add(1, 300_000, now=LATER + DAY)
    note(store, home, now=LATER + DAY)
    assert lowered(store) == []
    add(1, 280_000, now=LATER + 2 * DAY)
    note(store, home, now=LATER + 2 * DAY)
    assert lowered(store) == [(home, 300_000, 280_000)]  # it does cost less, since the first day
    assert store.drops.news() == 0


def test_a_drop_that_comes_while_the_page_is_open_is_still_news(store, add, home):
    add(1, 270_000, now=LATER + 9 * DAY)
    note(store, home, now=LATER + 9 * DAY)
    store.drops.seen({home: LATER}, LATER + 9 * DAY)  # the page only showed the first one
    assert store.drops.news() == 1


def test_a_price_that_goes_back_up_is_no_longer_a_drop(store, add, home):
    add(1, 300_000, now=LATER + DAY)
    note(store, home, now=LATER + DAY)
    assert (lowered(store), store.drops.news()) == ([], 0)


def test_a_home_that_is_gone_is_not_shown(store, home):
    store.listings.close(store.board.estate(home).listings[0].id, LATER + DAY)
    assert (lowered(store), store.drops.news()) == ([], 0)


@pytest.mark.parametrize("choice", [Choice.TO_CONTACT, Choice.VISIT_PLANNED])
def test_a_home_that_the_user_keeps_matters_whatever_the_search_says(store, add, home, choice):
    add(1, 280_000, now=LATER, outcome="discarded")
    assert lowered(store) == []
    decide(store, home, choice, START)
    assert lowered(store) == [(home, 300_000, 280_000)]


def test_a_home_found_too_dear_comes_back_when_it_costs_less(store, home):
    decide(store, home, Choice.DISCARDED, START + DAY, Refusal.PRICE)
    assert lowered(store) == [(home, 300_000, 280_000)]
    decide(store, home, Choice.DISCARDED, LATER + DAY, Refusal.PRICE)  # it still is, for that price
    assert (lowered(store), store.drops.news()) == ([], 0)


def test_a_home_found_too_dear_has_to_cost_less_than_on_that_day(store, add, home):
    decide(store, home, Choice.DISCARDED, LATER + DAY, Refusal.PRICE)
    for day, price in ((2, 300_000), (3, 280_000), (4, 279_500)):
        add(1, price, now=LATER + day * DAY)
        note(store, home, now=LATER + day * DAY)
        assert (lowered(store), store.drops.news()) == ([], 0), price
    add(1, 270_000, now=LATER + 5 * DAY)
    note(store, home, now=LATER + 5 * DAY)
    assert [(one, price) for one, _, price in lowered(store)] == [(home, 270_000)]


@pytest.mark.parametrize("reason", [None, *(set(Refusal) - {Refusal.PRICE})])
def test_a_home_discarded_for_anything_else_never_comes_back(store, home, reason):
    decide(store, home, Choice.DISCARDED, START, reason)
    assert (lowered(store), store.drops.news()) == ([], 0)


def test_a_home_that_no_active_search_wants_is_not_shown(store, home, search_id):
    store.searches.save(a_search(id=search_id, active=False), LATER)
    assert lowered(store) == []


def test_a_home_put_back_for_less_is_a_drop_until_the_user_says_otherwise(store, add):
    was = add(1)
    store.listings.close(was.id, START + 20 * DAY)
    back = add(2, 280_000, now=LATER)
    store.homes.settle(was, back, SAME, Judge.RULES, LATER)
    home = store.listings.get(back.id).property_id
    assert note(store, home) == 1
    (only,), _ = store.drops.lowered(20)
    assert only.drop.cause is Cause.RELISTED
    assert (only.drop.was_id, only.drop.listing_id) == (was.id, back.id)
    assert store.homes.separate(back.id, home, LATER) is not None
    assert (lowered(store), store.drops.news()) == ([], 0)  # before the loop has looked again


def test_the_last_noticed_comes_first_a_page_at_a_time(store, add):
    homes = []
    for number in range(5):
        add(number)
        homes.append(add(number, 280_000, now=LATER).property_id)
        note(store, homes[-1], now=LATER + number * timedelta(hours=1))
    first, total = store.drops.lowered(2)
    assert ([one.home for one in first], total) == (homes[:-3:-1], 5)
    rest, total = store.drops.lowered(9, 2)
    assert ([one.home for one in rest], total) == (homes[2::-1], 5)
    assert store.drops.lowered(9, 40) == ([], 5)


@pytest.fixture
def pair(store, add):
    """One that is gone, and one just put on sale that looks like it."""
    was = add(1)
    store.listings.close(was.id, START + 20 * DAY)
    back = add(2, 280_000, now=LATER)
    store.homes.settle(was, back, UNSURE, Judge.RULES, LATER)
    return store.listings.get(was.id), back


def test_a_home_that_may_be_one_that_is_gone_is_for_the_user_to_tell(store, pair):
    was, back = pair
    assert store.drops.maybe_back() == [
        MaybeBack(back.property_id, back.id, was.property_id, ("même terrain de 812 m²",))
    ]


def test_told_apart_they_are_never_asked_about_again(store, pair):
    was, back = pair
    assert store.homes.tell_apart(back.property_id, was.property_id, LATER)
    assert store.drops.maybe_back() == []
    store.homes.settle(was, back, SAME, Judge.RULES, LATER)  # the user has the last word
    assert store.listings.get(back.id).property_id != store.listings.get(was.id).property_id


def test_put_together_they_are_one_home_that_costs_less(store, pair):
    was, back = pair
    home = store.homes.put_back(back.id, was.property_id, LATER)
    assert store.drops.maybe_back() == []
    assert not store.homes.tell_apart(back.property_id, was.property_id, LATER)  # too late
    store.matches.save(1, {home: Verdict(Outcome.KEPT, ())}, LATER)
    note(store, home)
    assert lowered(store) == [(home, 300_000, 280_000)]


@pytest.mark.parametrize("stays", [0, 1])
def test_put_together_they_are_judged_as_the_one_for_sale(store, add, search_id, stays):
    """The one that is gone was too dear for the search. Not the one that came back for less."""
    was = add(1, 450_000, outcome="discarded")
    store.listings.close(was.id, START + 20 * DAY)
    back = add(2, 390_000, now=LATER)
    homes = was.property_id, back.property_id
    if stays == 1:  # the one that the user follows is the one that remains
        decide(store, homes[1], Choice.TO_CONTACT, LATER)
    store.homes.settle(was, back, SAME, Judge.RULES, LATER)
    home = store.listings.get(back.id).property_id
    assert store.listings.get(was.id).property_id == home == homes[stays]
    assert store.matches.of(home)[search_id].outcome is Outcome.KEPT


def test_nothing_is_asked_about_a_home_that_the_user_no_longer_wants(store, pair):
    was, back = pair
    decide(store, was.property_id, Choice.DISCARDED, START, Refusal.CONDITION)
    assert store.drops.maybe_back() == []
    decide(store, was.property_id, Choice.DISCARDED, START, Refusal.PRICE)
    assert [one.was for one in store.drops.maybe_back()] == [was.property_id]
    decide(store, back.property_id, Choice.TO_CONTACT, LATER)  # a choice would be lost
    assert store.drops.maybe_back() == []


def test_nothing_is_asked_while_the_first_one_is_still_for_sale(store, add):
    was, back = add(1), add(2, 280_000, now=LATER)
    store.homes.settle(was, back, UNSURE, Judge.RULES, LATER)
    assert store.drops.maybe_back() == []


def test_nothing_is_asked_about_a_home_that_costs_as_much(store, add):
    was = add(1)
    store.listings.close(was.id, START + 20 * DAY)
    back = add(2, 299_500, now=LATER)
    store.homes.settle(was, back, UNSURE, Judge.RULES, LATER)
    assert store.drops.maybe_back() == []


def test_a_third_listing_does_not_ask_again_what_the_user_has_told(store, add, pair):
    was, back = pair
    assert store.homes.tell_apart(back.property_id, was.property_id, LATER)
    third = add(3, 279_000, now=LATER + DAY, source="autre")
    store.homes.settle(back, third, SAME, Judge.RULES, LATER + DAY)
    store.homes.settle(was, third, UNSURE, Judge.RULES, LATER + DAY)
    assert store.drops.maybe_back() == []


def test_a_home_may_look_like_several_that_are_gone(store, add):
    was, closer = add(1), add(3, 310_000)
    for one in (was, closer):
        store.listings.close(one.id, START + 20 * DAY)
    back = add(2, 280_000, now=LATER)
    store.homes.settle(was, back, UNSURE, Judge.RULES, LATER)
    store.homes.settle(closer, back, Comparison(Likeness.UNSURE, (), 0.9), Judge.RULES, LATER)
    assert [one.was for one in store.drops.maybe_back()] == [closer.property_id, was.property_id]


def test_nothing_is_asked_about_what_was_there_before_scout(store, add):
    was = add(1)
    store.listings.close(was.id, START + 20 * DAY)
    back = add(2, 280_000, now=LATER, stock=True)
    store.homes.settle(was, back, UNSURE, Judge.RULES, LATER)
    assert store.drops.maybe_back() == []


def test_a_home_found_too_dear_is_read_again_each_week(store, add):
    dear = add(1)
    assert store.listings.refused_for_its_price("exemple", LATER) == []
    decide(store, dear.property_id, Choice.DISCARDED, START, Refusal.PRICE)
    assert [one.id for one in store.listings.refused_for_its_price("exemple", LATER)] == [dear.id]
    assert store.listings.refused_for_its_price("exemple", START) == []  # read since
    assert store.listings.refused_for_its_price("autre", LATER) == []
    decide(store, dear.property_id, Choice.DISCARDED, START, Refusal.PLACE)
    assert store.listings.refused_for_its_price("exemple", LATER) == []
