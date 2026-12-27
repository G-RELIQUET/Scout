from dataclasses import replace
from datetime import timedelta

import pytest

from scout.core.agency import Agency, AgencyState, Clues, Look, Standing
from scout.core.listing import Kind
from scout.core.scope import Scope, Zone
from scout.core.state import SourceInfo, SourceStatus, Texts
from scout.store import Store
from scout.store.agencies import SOLD_THERE
from tests.fakes import START

HOUR, DAY = timedelta(hours=1), timedelta(days=1)
NANTES = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44109"})),))
AROUND = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44109", "44143"})),))


def agency(name):
    site = f"{name}.example"
    return Agency(site=site, name=name.title(), home=f"https://{site}/", offices=((47.2, -1.5),))


QUAI, PONT, PLACE = agency("quai"), agency("pont"), agency("place")
READ = Look(
    standing=Standing.READ,
    reader="netty",
    clues=Clues(maps=("https://quai.example/sitemap.xml",), shapes=("/vente/",)),
    notice="https://quai.example/mentions",
)


@pytest.fixture
def store(tmp_path) -> Store:
    store = Store.open(tmp_path / "scout.db")
    store.agencies.follow([QUAI, PONT, PLACE], NANTES)
    return store


def followed(store):
    return [one.state.info.key for one in store.agencies.all()]


def to_look_at(store, now=START):
    return [one.state.info.label for one in store.agencies.to_look_at(now)]


def to_visit(store, now=START):
    return [one.state.info.label for one in store.agencies.to_visit(now)]


def test_agencies_come_in_the_order_they_were_given(store):
    first = store.agencies.all()[0]
    info = SourceInfo(key=QUAI.site, label="Quai", home=QUAI.home, kinds=SOLD_THERE)
    assert first == AgencyState(state=replace(first.state, info=info))
    assert first.look.standing is Standing.NEW
    assert followed(store) == ["quai.example", "pont.example", "place.example"]


def test_its_town_is_that_of_the_last_searches(store):
    assert store.agencies.get("quai.example").town is None
    for town in ("Nantes", "Rezé"):
        store.agencies.follow([replace(QUAI, town=town)], NANTES)
        assert store.agencies.get("quai.example").town == town


def test_one_that_is_too_far_now_rests_and_comes_back_as_it_was(store):
    store.agencies.looked(QUAI.site, READ, START)
    store.sources.enable(QUAI.site, False)
    store.agencies.follow([PONT], NANTES)
    assert followed(store) == ["pont.example"]
    assert store.agencies.get(QUAI.site) is None
    store.agencies.follow([PONT, replace(QUAI, name="Quai Neuf")], NANTES)
    back = store.agencies.get(QUAI.site)
    assert back == store.agencies.all()[1]
    assert (back.look, back.looked_at, back.state.enabled) == (READ, START, False)
    assert back.state.info.label == "Quai Neuf"


def test_the_networks_of_an_update_of_scout_leave_the_agencies_alone(store):
    network = SourceInfo(key="reseau", label="Réseau", home="https://r.example", kinds=SOLD_THERE)
    store.sources.register([network])
    assert [state.info.key for state in store.sources.all()] == ["reseau"]
    store.sources.register([])
    assert store.sources.all() == []
    assert len(followed(store)) == 3
    assert store.sources.get(QUAI.site) == store.agencies.get(QUAI.site).state


def test_a_new_one_is_looked_at_once_and_again_after_a_month(store):
    assert to_look_at(store) == ["Quai", "Pont", "Place"]
    assert [one.state.info.label for one in store.agencies.to_look_at(START, 1)] == ["Quai"]
    closed = Look(standing=Standing.CONDITIONS, clause="Non.", notice="https://quai.example/cgu")
    for one, look in ((QUAI, closed), (PONT, Look(standing=Standing.REFUSED)), (PLACE, READ)):
        store.agencies.looked(one.site, look, START)
    assert to_look_at(store, START + 29 * DAY) == []
    assert to_look_at(store, START + 30 * DAY) == ["Quai", "Pont", "Place"]


@pytest.mark.parametrize("standing", set(Standing) - {Standing.NEW, Standing.REFUSED})
def test_a_site_that_gave_nothing_gets_another_look_a_week_later(store, standing):
    """It was down that day, or its agency had sold all that it had. Or its conditions could
    not be read, on a site known until then too."""
    store.agencies.looked(QUAI.site, Look(standing=standing), START)
    store.agencies.looked(PONT.site, Look(standing=Standing.REFUSED), START)
    assert to_look_at(store, START + 6 * DAY) == ["Place"]
    assert to_look_at(store, START + 7 * DAY) == ["Quai", "Place"]


def test_a_site_made_again_is_looked_at_the_next_day(store):
    store.agencies.looked(QUAI.site, READ, START - 2 * DAY)
    assert "Quai" not in to_look_at(store)
    store.sources.failed(QUAI.site, START - DAY, SourceStatus.CHANGED, "Illisible.")
    assert "Quai" in to_look_at(store)
    store.agencies.looked(QUAI.site, READ, START)
    assert "Quai" not in to_look_at(store, START + 23 * HOUR)


def test_nobody_insists(store):
    store.sources.enable(QUAI.site, False)
    store.sources.refused(PONT.site, START, START + DAY, "Ce site refuse Scout.")
    store.sources.failed(PLACE.site, START, SourceStatus.UNREACHABLE, "Pas de réponse.")
    assert to_look_at(store, START + 5 * HOUR) == []
    assert to_look_at(store, START + 6 * HOUR) == ["Place"]
    assert to_look_at(store, START + DAY) == ["Pont", "Place"]


def test_one_that_can_be_read_is_visited_twice_a_day(store):
    assert to_visit(store) == []
    store.agencies.looked(QUAI.site, READ, START)
    store.agencies.looked(PONT.site, READ, START)
    assert to_visit(store) == ["Quai", "Pont"]
    store.sources.surveyed(QUAI.site, START, listed=1, unplaced=0, coverage=NANTES)
    assert to_visit(store) == ["Quai", "Pont"]  # its pages are still to be opened
    store.agencies.visited(QUAI.site, START)
    store.sources.failed(PONT.site, START, SourceStatus.CHANGED, "Illisible.")
    store.agencies.visited(PONT.site, START)
    assert to_visit(store, START + 11 * HOUR) == []
    assert to_visit(store, START + 12 * HOUR) == ["Quai", "Pont"]
    store.sources.enable(QUAI.site, False)
    store.sources.refused(PONT.site, START, START + DAY, "Ce site refuse Scout.")
    assert to_visit(store, START + 12 * HOUR) == []


def test_a_visit_without_an_answer_is_made_again_within_the_hour(store):
    store.agencies.looked(QUAI.site, READ, START)
    store.sources.failed(QUAI.site, START, SourceStatus.UNREACHABLE, "Pas de réponse.")
    store.agencies.visited(QUAI.site, START)
    assert to_visit(store, START + 59 * timedelta(minutes=1)) == []
    assert to_visit(store, START + HOUR) == ["Quai"]


def test_a_wider_search_sends_scout_back_to_the_sites_at_once(store):
    for one in (QUAI, PONT):
        store.agencies.looked(one.site, READ, START)
    store.sources.surveyed(QUAI.site, START, listed=1, unplaced=0, coverage=NANTES)
    store.sources.surveyed(PONT.site, START, listed=1, unplaced=0, coverage=AROUND)
    for one in (QUAI, PONT):
        store.agencies.visited(one.site, START)
    store.agencies.follow([QUAI, PONT, PLACE], NANTES)
    assert to_visit(store) == []
    store.agencies.follow([QUAI, PONT, PLACE], AROUND)
    assert to_visit(store) == ["Quai"]


def test_what_was_learned_of_a_site_is_kept(store):
    store.sources.failed(QUAI.site, START, SourceStatus.UNREACHABLE, "Pas de réponse.")
    store.agencies.looked(QUAI.site, READ, START)
    one = store.agencies.all()[0]
    assert (one.look, one.looked_at) == (READ, START)
    # Its listings are fetched at the next pass, whatever happened before.
    assert (one.state.status, one.state.problem, one.state.tried_at) == (
        SourceStatus.NEW,
        None,
        None,
    )


def test_those_whose_notice_forbids_a_copy_are_known_even_out_of_reach(store):
    """One whose notice can't be found is left alone by Scout, but forbids nothing."""
    forbids = Look(standing=Standing.CONDITIONS, notice=QUAI.home, clause="Toute copie…")
    store.agencies.looked(QUAI.site, forbids, START)
    store.agencies.looked(PONT.site, Look(standing=Standing.CONDITIONS), START)
    store.agencies.looked(PLACE.site, READ, START)
    assert store.agencies.closed() == {QUAI.site}
    store.agencies.follow([PLACE], NANTES)
    assert store.agencies.closed() == {QUAI.site}
    store.agencies.looked(QUAI.site, READ, START)  # it has changed its mind
    assert store.agencies.closed() == set()


def test_they_can_all_be_turned_off(store):
    assert store.agencies.are_wanted()
    store.agencies.want(False)
    assert not store.agencies.are_wanted()
    store.agencies.want(True)
    assert store.agencies.are_wanted()


def test_a_site_that_keeps_its_texts_from_claude_is_known_among_all(store):
    network = SourceInfo(key="reseau", label="Réseau", home="https://r.example", kinds=SOLD_THERE)
    store.sources.register([network])
    assert store.sources.reserved() == set()
    store.sources.lets("reseau", Texts.EXTRACT)
    store.sources.lets(QUAI.site, Texts.NOT_BY_AI)
    assert store.sources.reserved() == {"reseau", QUAI.site}
