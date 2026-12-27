"""Verdicts, choices of the user, and what the pages make of them."""

import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from scout.core.criteria import Between, Commune, Communes, Criterion, Level, OneOf, Search
from scout.core.decision import Choice, Decision, Refusal
from scout.core.listing import Channel, ListingDraft
from scout.core.verdict import Finding, Judgment, Outcome, Verdict
from scout.store import Store
from scout.store.board import Tab
from tests.fakes import START

LATER = START + timedelta(hours=1)
SEARCH = Search(
    name="Maison",
    criteria=(
        Criterion("kind", Level.REQUIRED, OneOf(frozenset({"house"}))),
        Criterion("cities", Level.REQUIRED, Communes((Commune("44109", "Nantes", "44000"),))),
        Criterion("price", Level.REQUIRED, Between(maximum=350_000)),
    ),
)


def refusal(key: str, *, strict: bool = False) -> Judgment:
    finding = Finding.UNKNOWN if strict else Finding.NOT_MET
    return Judgment(key, Level.REQUIRED, finding, "Raison inventée", strict=strict)


KEPT = Verdict(Outcome.KEPT, (Judgment("price", Level.REQUIRED, Finding.MET, "Dans le budget"),))
TO_CHECK = Verdict(Outcome.TO_CHECK, (Judgment("rooms", Level.REQUIRED, Finding.UNKNOWN, "?"),))
TOO_DEAR = Verdict(Outcome.DISCARDED, (refusal("price"),))


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.open(tmp_path / "scout.db")


@pytest.fixture
def search_id(store) -> int:
    return store.searches.save(SEARCH, START).id


@pytest.fixture
def add(store, search_id):
    """A property with its verdict. Returns its id."""
    names = iter(range(1000))

    def write(verdict: Verdict | None = KEPT, moment=START, **options) -> int:
        draft = ListingDraft(source="exemple", external_id=str(next(names)), channel=Channel.SITE)
        listing = store.listings.save(draft, moment, **options).listing
        store.matches.save(search_id, {listing.property_id: verdict}, moment)
        return listing.property_id

    return write


def shown(store: Store, search_id: int, tab: Tab, **options) -> list[int]:
    return [home.id for home in store.board.inbox(search_id, tab, **options).estates]


def test_a_conclusion_moves_only_when_it_changes(store, search_id, add):
    home = add(KEPT)
    assert store.matches.save(search_id, {home: KEPT}, LATER) == 0
    assert store.matches.save(search_id, {home: TOO_DEAR}, LATER) == 1
    assert store.matches.of(home) == {search_id: TOO_DEAR}


def test_the_score_is_part_of_the_conclusion(store, search_id, add):
    """An older Scout gave none: a home judged the same way gets its own."""
    home = add(KEPT)
    assert store.matches.save(search_id, {home: replace(KEPT, score=82.5)}, LATER) == 1
    assert store.matches.save(search_id, {home: replace(KEPT, score=82.5)}, LATER) == 0
    assert store.matches.of(home)[search_id].score == 82.5


def test_a_property_that_is_no_concern_of_the_search_has_no_conclusion(store, search_id, add):
    home, other = add(), add()
    assert store.matches.save(search_id, {home: None, other: KEPT}, LATER) == 0
    assert store.matches.of(home) == {}
    assert store.matches.of(other) == {search_id: KEPT}


def test_a_search_deleted_meanwhile_is_left_alone(store, search_id, add):
    home = add()
    store.searches.delete(search_id)
    assert store.matches.save(search_id, {home: KEPT}, LATER) == 0


def test_each_drawer_holds_its_own_properties(store, search_id, add):
    news, stock, dear = add(), add(starting_stock=True), add(TOO_DEAR)
    sorted_home, withdrawn = add(), add()
    store.decisions.save(sorted_home, Decision(choice=Choice.TO_CONTACT, decided_at=LATER))
    store.listings.withdraw([store.board.estate(withdrawn).listings[0].id], LATER)
    drawer = store.board.inbox(search_id, Tab.NEW)
    assert drawer.counts == {Tab.NEW: 1, Tab.STOCK: 1, Tab.DISCARDED: 1}
    assert [home.id for home in drawer.estates] == [news]
    assert shown(store, search_id, Tab.STOCK) == [stock]
    assert shown(store, search_id, Tab.DISCARDED) == [dear]


def test_the_best_come_first_then_the_most_recent(store, search_id, add):
    old = add(replace(KEPT, score=60))
    recent = add(replace(KEPT, score=60), moment=LATER)
    not_scored = add(KEPT, moment=LATER)  # by an older Scout
    doubtful = add(replace(TO_CHECK, score=90), moment=LATER)  # maybe not one that suits
    best = add(replace(KEPT, score=80))
    assert shown(store, search_id, Tab.NEW) == [best, recent, old, not_scored, doubtful]
    page = store.board.inbox(search_id, Tab.NEW, limit=2, offset=1)
    assert ([home.id for home in page.estates], page.total) == ([recent, old], 5)
    beyond = store.board.inbox(search_id, Tab.NEW, limit=2, offset=6)
    assert (beyond.estates, beyond.total) == ((), 5)


def test_a_home_knows_which_drawer_is_its_own(store, search_id, add):
    """Even while the user follows it: that is where it goes back."""
    homes = {Tab.NEW: add(), Tab.STOCK: add(starting_stock=True), Tab.DISCARDED: add(TOO_DEAR)}
    for tab, home in homes.items():
        assert shown(store, search_id, tab) == [home]
        assert store.board.estate(home).tab(search_id) is tab
    kept = homes[Tab.NEW]
    store.decisions.save(kept, Decision(choice=Choice.TO_CONTACT, decided_at=LATER))
    assert store.board.estate(kept).tab(search_id) is Tab.NEW
    assert store.board.estate(kept).tab(search_id + 1) is None, "no concern of that one"
    store.listings.withdraw([store.board.estate(kept).listings[0].id], LATER)
    assert store.board.estate(kept).tab(search_id) is None


def test_what_has_just_come_is_not_hidden_behind_the_day_before(store, search_id, add):
    """However well it suits: a user who looks once a day starts with what is new."""
    before = add(replace(KEPT, score=90))
    doubtful = add(TO_CHECK, moment=START + timedelta(days=1))
    today = add(replace(KEPT, score=40), moment=START + timedelta(days=1))
    assert shown(store, search_id, Tab.NEW) == [today, doubtful, before]


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="Windows only knows its own time zone")
def test_a_day_is_the_one_of_the_user(store, search_id, add, monkeypatch):
    """Half past midnight in Paris is still the day before in Greenwich."""
    monkeypatch.setenv("TZ", "Europe/Paris")
    time.tzset()
    try:
        night = datetime(2026, 7, 14, 22, 30, tzinfo=UTC)  # 00:30 on the 15th
        evening_before = add(replace(KEPT, score=90), moment=night - timedelta(hours=1))
        best = add(replace(KEPT, score=80), moment=night)
        last = add(replace(KEPT, score=40), moment=night + timedelta(hours=10))
        assert shown(store, search_id, Tab.NEW) == [best, last, evening_before]
    finally:
        monkeypatch.undo()
        time.tzset()


def test_a_criterion_too_strict_shows(store, search_id, add):
    dear = add(TOO_DEAR)
    silent = add(Verdict(Outcome.DISCARDED, (refusal("energy_class", strict=True),)))
    wished = Judgment("garden", Level.WISHED, Finding.NOT_MET, "Pas de jardin")
    also_dear = add(Verdict(Outcome.DISCARDED, (refusal("price"), wished)))
    add(Verdict(Outcome.DISCARDED, (refusal("price"), refusal("rooms"))))  # no single culprit
    drawer = store.board.inbox(search_id, Tab.DISCARDED)
    assert (drawer.total, drawer.refusals) == (4, {"price": 2, "energy_class": 1})
    assert shown(store, search_id, Tab.DISCARDED, because="price") == [also_dear, dear]
    assert store.board.inbox(search_id, Tab.DISCARDED, because="price", limit=1).total == 2
    assert store.board.inbox(search_id, Tab.DISCARDED, because="rooms").total == 0
    assert shown(store, search_id, Tab.DISCARDED, because="energy_class") == [silent]
    assert store.board.inbox(search_id, Tab.NEW).refusals == {}


def test_the_choice_of_the_user_is_kept_replaced_and_undone(store, search_id, add):
    home = add()
    refused = Decision(
        choice=Choice.DISCARDED, reason=Refusal.PRICE, note="Trop loin aussi", decided_at=START
    )
    assert store.decisions.save(home, refused)
    assert store.decisions.get(home) == refused
    visited = Decision(choice=Choice.VISITED, decided_at=LATER)
    assert store.decisions.save(home, visited)
    assert store.board.estate(home).decision == visited
    store.decisions.delete(home)
    assert store.decisions.get(home) is None
    assert shown(store, search_id, Tab.NEW) == [home]


def test_there_is_nothing_to_decide_about_an_unknown_property(store):
    assert not store.decisions.save(42, Decision(choice=Choice.VISITED, decided_at=START))
    assert store.board.estate(42) is None


def test_sorted_properties_come_back_the_last_ahead(store, add):
    first, second, other = add(), add(), add()
    for home, choice, moment in (
        (first, Choice.TO_CONTACT, START),
        (second, Choice.VISITED, LATER),
        (other, Choice.DISCARDED, LATER),
    ):
        store.decisions.save(home, Decision(choice=choice, decided_at=moment))
    kept = [Choice.TO_CONTACT, Choice.VISITED]
    assert [home.id for home in store.board.decided(kept)] == [second, first]
    assert [home.id for home in store.board.decided(kept, limit=1, offset=1)] == [first]
    assert store.board.choices() == dict.fromkeys(Choice, 0) | {
        Choice.TO_CONTACT: 1,
        Choice.VISITED: 1,
        Choice.DISCARDED: 1,
    }


def test_the_homes_worth_knowing_more_of(store, search_id, add):
    """Followed, then kept, then to check, the last to come first."""
    kept, to_check = [add(KEPT, START + timedelta(hours=n)) for n in (3, 2)], add(TO_CHECK, LATER)
    refused, discarded = add(TOO_DEAR), add(KEPT)
    followed, gone = add(TOO_DEAR), add(KEPT)
    lost = add(KEPT)
    for home, choice, moment in (
        (discarded, Choice.DISCARDED, LATER),
        (followed, Choice.VISITED, START),
        (gone, Choice.TO_CONTACT, LATER),
    ):
        store.decisions.save(home, Decision(choice=choice, decided_at=moment))
    withdrawn = [one.id for home in (gone, lost) for one in store.board.estate(home).listings]
    store.listings.withdraw(withdrawn, LATER)

    def seen(**options) -> list[int]:
        return [home[0].property_id for home in store.board.in_sight(**options)]

    assert seen() == [gone, followed, *kept, to_check]
    assert refused not in seen()
    assert seen(limit=2) + seen(limit=2, offset=2) + seen(limit=2, offset=4) == seen()
    # Another search keeps what the first one leaves to check: once, at its best place.
    other = store.searches.save(replace(SEARCH, name="Autre"), START).id
    store.matches.save(other, {to_check: KEPT, kept[0]: TOO_DEAR}, START)
    assert seen() == [gone, followed, *kept, to_check]
    store.searches.save(replace(SEARCH, id=search_id, active=False), START)
    assert seen() == [gone, followed, to_check]


def test_listings_of_interest_are_read_again_and_no_other(store, search_id, add):
    def opened(verdict: Verdict | None = KEPT, moment=START) -> int:
        return add(verdict, moment, whole_page=True)

    kept, doubtful, loved = opened(), opened(TO_CHECK), opened(TOO_DEAR)
    dear, refused, given_up, unread = opened(TOO_DEAR), opened(), opened(), add()
    steady = opened(Verdict(Outcome.DISCARDED, (refusal("price_drop"),)))
    opened(Verdict(Outcome.DISCARDED, (refusal("price"), refusal("price_drop"))))
    just_read = opened(moment=LATER)
    for home, choice in (
        (loved, Choice.VISIT_PLANNED),
        (refused, Choice.DISCARDED),
        (given_up, Choice.GIVEN_UP),
    ):
        store.decisions.save(home, Decision(choice=choice, decided_at=START))

    def followed() -> set[int]:
        return {listing.property_id for listing in store.listings.to_follow("exemple", LATER)}

    assert followed() == {kept, doubtful, loved, steady}
    assert not {dear, unread, just_read} & followed()
    store.searches.save(replace(SEARCH, active=False, id=search_id), LATER)
    assert followed() == {loved}


def test_only_its_price_may_keep_a_listing_from_the_user_for_it_to_be_looked_at_again(
    store, search_id, add
):
    both = Verdict(Outcome.DISCARDED, (refusal("price"), refusal("rooms")))
    dear, given_up, sold = (add(TOO_DEAR, whole_page=True) for _ in range(3))
    for verdict in (KEPT, TO_CHECK, both, None):
        add(verdict, whole_page=True)
    add(TOO_DEAR)  # its page was never read: it waits with the others
    add(TOO_DEAR, moment=LATER, whole_page=True)  # just read
    store.decisions.save(given_up, Decision(choice=Choice.GIVEN_UP, decided_at=START))
    store.listings.withdraw([store.board.estate(sold).listings[0].id], START)

    def too_dear() -> list[int]:
        return [listing.property_id for listing in store.listings.too_dear("exemple", LATER)]

    assert too_dear() == [dear]
    assert store.listings.too_dear("autre", LATER) == []
    store.searches.save(replace(SEARCH, active=False, id=search_id), LATER)
    assert too_dear() == []
