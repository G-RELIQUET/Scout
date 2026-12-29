"""What there is to tell the user on the screen, told once."""

from datetime import timedelta

import pytest

from scout.core.decision import Choice, Decision
from scout.core.home import lowered as fallen
from scout.core.listing import Channel
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.verdict import Outcome, Verdict
from scout.store import Store
from tests.fakes import START, a_listing, a_search

HOUR, DAY = timedelta(hours=1), timedelta(days=1)
SAME = Comparison(Likeness.SAME, ("même terrain de 812 m²",))


@pytest.fixture
def store(tmp_path):
    store = Store.open(tmp_path / "scout.db")
    store.notices.enable(True, START)
    return store


@pytest.fixture
def add(store):
    """A listing of its own home. Again, for another price."""
    search = store.searches.save(a_search(), START).id

    def save(name, price=300_000, *, hours=1, stock=False, outcome="kept", opened=True, **options):
        now = START + hours * HOUR
        draft = a_listing(options={"external_id": name, **options}, price=price)
        saved = store.listings.save(draft, now, whole_page=opened, starting_stock=stock).listing
        verdict = Verdict(Outcome(outcome), ())
        store.matches.save(search, {saved.property_id: verdict}, now)
        listings = store.board.estate(saved.property_id).listings
        store.drops.note({tuple(one.id for one in listings): fallen(listings)}, now)
        return saved

    return save


def counted(store):
    news = store.notices.news()
    drops = sum(one.is_drop for one in news)
    return (len(news) - drops, drops) if news else None


def tell(store, now=START + 100 * HOUR):
    store.notices.told(store.notices.news(), now)


def test_nobody_is_told_who_did_not_ask(tmp_path):
    store = Store.open(tmp_path / "other.db")
    assert store.notices.wanted_since() is None
    assert store.notices.news() == []
    assert store.notices.last() is None


def test_a_new_home_is_told_once(store, add):
    assert counted(store) is None
    add("A1", outcome="kept")
    add("A2", outcome="to_check", hours=2)
    assert counted(store) == (2, 0)
    tell(store, START + 3 * HOUR)
    assert counted(store) is None
    assert store.notices.last() == START + 3 * HOUR
    add("A3", hours=4)
    assert counted(store) == (1, 0)


def test_what_is_not_worth_a_look_is_not_told(store, add):
    add("A1", outcome="discarded")
    add("A2", stock=True)  # on sale before Scout knew the site
    add("A3", channel=Channel.EXTENSION)  # the user has just sent it
    add("A6", channel=Channel.PASTE)
    sorted_out = add("A4").property_id
    store.decisions.save(sorted_out, Decision(choice=Choice.TO_CONTACT, decided_at=START + HOUR))
    gone = add("A5")
    store.listings.close(gone.id, START + 2 * HOUR)
    assert counted(store) is None


def test_a_home_sold_by_one_more_agency_is_no_news(store, add):
    one = add("A1")
    tell(store)
    other = add("A2", hours=3)
    assert counted(store) == (1, 0)
    store.homes.settle(one, other, SAME, Judge.RULES, START + 3 * HOUR)
    assert counted(store) is None
    home = store.listings.get(one.id).property_id
    store.homes.separate(other.id, home, START + 4 * HOUR)
    assert counted(store) == (1, 0)  # another home after all, that nobody was told of


def test_a_home_back_under_another_number_is_no_news(store, add):
    """The user has seen it among those that were for sale on the first day."""
    old = add("A1", stock=True)
    store.listings.close(old.id, START + 2 * HOUR)
    back = add("A2", hours=3)
    assert counted(store) == (1, 0)
    store.homes.settle(old, back, SAME, Judge.RULES, START + 3 * HOUR)
    assert counted(store) is None


def test_put_back_to_sort_a_home_is_no_news(store, add):
    home = add("A1").property_id
    store.decisions.save(home, Decision(choice=Choice.TO_CONTACT, decided_at=START + HOUR))
    store.decisions.delete(home)  # in front of the user
    assert counted(store) is None


def test_a_new_home_that_costs_less_counts_once(store, add):
    """Too dear for ten days, it comes within the budget: one home, not two pieces of news."""
    add("A1", 360_000, outcome="discarded")
    add("A1", 340_000, hours=240)
    assert counted(store) == (0, 1)
    assert store.notices.news()[0].came_at == START + 240 * HOUR
    tell(store)
    assert counted(store) is None


def test_what_scout_knows_of_a_home(store, add):
    add("A1", opened=False)
    add("A2", opened=False, channel=Channel.MAIL, source="autre")  # never opened by Scout
    add("A3", hours=5)
    news = {one.home: (one.is_known, one.came_at) for one in store.notices.news()}
    assert list(news.values()) == [
        (False, START + HOUR),
        (True, START + HOUR),
        (True, START + 5 * HOUR),
    ]


def test_a_drop_is_told_once(store, add):
    home = add("A1").property_id
    tell(store)
    add("A1", 280_000)
    assert counted(store) == (0, 1)
    tell(store)
    assert counted(store) is None
    add("A1", 260_000, hours=3)
    assert counted(store) == (0, 1)
    store.drops.seen({home: START + 4 * HOUR}, START + 4 * HOUR)  # on the page « Baisses de prix »
    assert counted(store) is None


def test_what_comes_while_the_notice_shows_is_still_news(store, add):
    add("A1")
    add("A2")
    tell(store)
    add("A1", 280_000)
    news = store.notices.news()
    add("A2", 280_000)  # in the same second
    add("A3")
    store.notices.told(news, START + 3 * HOUR)
    assert counted(store) == (1, 1)


def test_a_clock_that_was_wrong_for_a_day_hides_nothing(store, add):
    add("A1")
    add("A2")
    tell(store)
    add("A1", 280_000, hours=24 * 365)  # this computer thinks that it is next year
    tell(store, START + 365 * DAY)
    add("A2", 280_000, hours=72)
    add("A3", hours=72)
    assert counted(store) == (1, 1)


def test_a_drop_noticed_while_the_home_was_too_dear_is_told_later(store, add):
    """The user widens the search: the drop is on the page « Baisses de prix » from then on."""
    add("A1", 370_000, stock=True, outcome="discarded")
    add("A1", 360_000, outcome="discarded")
    add("A2")
    assert counted(store) == (1, 0)
    tell(store)
    add("A1", 360_000, hours=2)
    assert counted(store) == (0, 1)


def test_a_price_that_goes_up_for_a_day_is_told_once(store, add):
    add("A1")
    tell(store)
    for hours, price in enumerate((280_000, 300_000, 280_000, 300_000, 280_000), start=2):
        add("A1", price, hours=hours)
        found = counted(store)
        assert found == ((0, 1) if hours == 2 else None), hours
        tell(store)


def test_a_refused_notice_is_still_news(store, add):
    add("A1")
    store.notices.refused(START + 2 * HOUR)
    assert store.notices.last() == START + 2 * HOUR
    assert counted(store) == (1, 0)


def test_turned_on_again_what_came_meanwhile_is_no_news(store, add):
    store.notices.enable(False, START + HOUR)
    add("A1", hours=2)
    add("A2", hours=2)
    add("A2", 280_000, hours=2)
    assert store.notices.wanted_since() is None
    assert counted(store) is None
    store.notices.enable(True, START + 3 * HOUR)
    assert store.notices.wanted_since() == START + 3 * HOUR
    assert counted(store) is None
    add("A3", hours=4)
    store.notices.enable(True, START + 5 * HOUR)  # it was on already: nothing is forgotten
    assert counted(store) == (1, 0)
