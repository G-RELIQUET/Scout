from dataclasses import replace
from datetime import timedelta

import pytest

from scout.core.listing import Kind
from scout.core.scope import Scope, Zone
from scout.core.state import RequestPurpose, SourceInfo, SourceState, SourceStatus, Texts
from scout.store import Store
from tests.fakes import START

LATER = START + timedelta(hours=1)
SAFTI = SourceInfo(
    key="exemple",
    label="Réseau Exemple",
    home="https://www.exemple.example",
    kinds=frozenset({Kind.HOUSE, Kind.LAND}),
)
OTHER = replace(SAFTI, key="autre", label="Autre réseau")
COVERAGE = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44109", "44162"})),))


@pytest.fixture
def store(tmp_path) -> Store:
    store = Store.open(tmp_path / "scout.db")
    store.sources.register([SAFTI, OTHER])
    return store


def test_a_new_site_is_enabled_and_has_no_history(store):
    assert store.sources.all() == [SourceState(info=OTHER), SourceState(info=SAFTI)]
    assert store.sources.coverage("exemple") == Scope()
    assert store.sources.get("unknown") is None


def test_an_update_of_scout_keeps_the_choice_of_the_user_and_the_state(store):
    store.sources.enable("exemple", False)
    store.sources.worked("exemple", LATER)
    store.sources.register([replace(SAFTI, label="Nouveau nom")])
    assert store.sources.all() == [
        SourceState(
            info=replace(SAFTI, label="Nouveau nom"),
            enabled=False,
            status=SourceStatus.WORKING,
            tried_at=LATER,
        )
    ]


def test_a_network_that_scout_no_longer_reads_is_out_of_the_list_but_not_forgotten(store):
    """Its listings stay for a while, and what it asks about their texts holds."""
    store.sources.enable("exemple", False)
    store.sources.lets("exemple", Texts.EXTRACT)
    store.sources.register([OTHER])
    assert store.sources.all() == [SourceState(info=OTHER)]
    assert store.sources.get("exemple") is None
    assert store.sources.reserved() == {"exemple"}
    assert store.sources.known()["exemple"] == ("Réseau Exemple", Texts.EXTRACT)
    store.sources.register([SAFTI, OTHER])  # by a later version
    state = store.sources.get("exemple")
    assert (state.enabled, state.texts) == (False, Texts.EXTRACT)


def test_an_unknown_site_can_not_be_enabled(store):
    assert store.sources.enable("exemple", False)
    assert not store.sources.enable("unknown", True)
    assert store.sources.coverage("unknown") == Scope()


def test_a_complete_survey_remembers_what_it_was_asked_for(store):
    store.sources.surveyed("exemple", LATER, listed=45_285, unplaced=3, coverage=COVERAGE)
    state = store.sources.get("exemple")
    assert (state.surveyed_at, state.listed, state.unplaced) == (LATER, 45_285, 3)
    assert state.tried_at == LATER
    assert store.sources.coverage("exemple") == COVERAGE


def test_the_count_of_unreadable_pages_is_kept(store):
    store.sources.unreadable("exemple", 4)
    assert store.sources.get("exemple").unreadable == 4


def test_a_site_closed_for_repairs_waits_without_a_refusal(store):
    until = LATER + timedelta(hours=3)
    store.sources.closed("exemple", LATER, until, "Ce site est fermé.")
    state = store.sources.get("exemple")
    assert (state.status, state.refusals) == (SourceStatus.UNREACHABLE, 0)
    assert (state.paused_until, state.tried_at) == (until, LATER)
    store.sources.worked("exemple", until)
    assert store.sources.get("exemple").paused_until is None


def test_refusals_add_up_until_a_turn_goes_well(store):
    for days in (1, 7):
        store.sources.refused("exemple", LATER, LATER + timedelta(days=days), "Le site a refusé.")
    state = store.sources.get("exemple")
    assert (state.status, state.refusals) == (SourceStatus.PAUSED, 2)
    assert (state.paused_until, state.problem) == (LATER + timedelta(days=7), "Le site a refusé.")
    assert store.sources.get("autre") == SourceState(info=OTHER)
    store.sources.worked("exemple", LATER + timedelta(days=7))
    assert store.sources.get("exemple") == SourceState(
        info=SAFTI, status=SourceStatus.WORKING, tried_at=LATER + timedelta(days=7)
    )


def test_a_failure_keeps_what_the_last_survey_gave(store):
    store.sources.surveyed("exemple", START, listed=10, unplaced=0, coverage=COVERAGE)
    store.sources.failed("exemple", LATER, SourceStatus.UNREACHABLE, "Le site ne répond pas.")
    state = store.sources.get("exemple")
    assert (state.status, state.problem) == (SourceStatus.UNREACHABLE, "Le site ne répond pas.")
    assert (state.surveyed_at, state.listed, state.tried_at) == (START, 10, LATER)


def test_the_pace_counts_from_the_end_of_the_last_request(store):
    requests = store.requests
    assert requests.last_moment("exemple") is None
    first = requests.start("exemple", RequestPurpose.LIST, "https://exemple.example/l.xml", START)
    assert requests.last_moment("exemple") == START
    requests.end(first, 200, START + timedelta(seconds=5))
    assert requests.last_moment("exemple") == START + timedelta(seconds=5)
    requests.start("autre", RequestPurpose.PAGE, "https://autre.example/1", LATER)
    assert requests.last_moment("exemple") == START + timedelta(seconds=5)


def test_only_pages_count_in_the_daily_limit(store):
    for purpose in (RequestPurpose.ROBOTS, RequestPurpose.LIST, RequestPurpose.PAGE):
        store.requests.start("exemple", purpose, "https://exemple.example/", LATER)
    store.requests.start("exemple", RequestPurpose.PAGE, "https://exemple.example/2", START)
    store.requests.start("autre", RequestPurpose.PAGE, "https://autre.example/", LATER)
    assert store.requests.pages_in_a_day("exemple", LATER) == 2
    only_one_sort = store.requests.pages_in_a_day("exemple", LATER, [RequestPurpose.RESULTS])
    assert only_one_sort == 0
    a_day_after = START + timedelta(days=1)
    assert store.requests.pages_in_a_day("exemple", a_day_after) == 1
    before = LATER - timedelta(seconds=1)  # the clock was wrong when they left
    assert store.requests.pages_in_a_day("exemple", before) == 1


def test_the_journal_shows_the_last_requests_and_forgets_the_old_ones(store):
    old = store.requests.start("autre", RequestPurpose.ROBOTS, "https://autre.example/r", START)
    new = store.requests.start("exemple", RequestPurpose.PAGE, "https://exemple.example/", LATER)
    store.requests.end(new, None, LATER)
    assert [request.id for request in store.requests.latest(10)] == [new, old]
    (request,) = store.requests.latest(10, "exemple")
    assert (request.purpose, request.status, request.ended_at) == (
        RequestPurpose.PAGE,
        None,
        LATER,
    )
    assert store.requests.forget_before(LATER) == 1
    assert [request.id for request in store.requests.latest(10)] == [new]
