"""The pass that asks the public services: what it asks, when, and what a failure stops."""

import asyncio
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

from scout.core.criteria import Criterion, Level, NoneOf, Place, Trip
from scout.core.decision import Choice, Decision
from scout.core.errors import (
    DailyLimitError,
    PageClosedError,
    PageGoneError,
    SiteChangedError,
    SiteRefusedError,
    SiteUnreachableError,
    StoreError,
)
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.public import Said, Service
from scout.core.risks import place_of
from scout.core.state import ControlKind, RunReport, SourceInfo, SourceState, SourceStatus
from scout.core.travel import questions
from scout.core.verdict import Outcome
from scout.search import rules
from scout.search.enrich.base import CLOSED, ServiceClosedError
from scout.search.steps import PublicPass, forget_trips
from scout.search.steps.enriching import AT_ONCE, EVERY, NO_ANSWER
from tests.fakes import START, a_square
from tests.search.steps.world import AT_LEAST_FOUR_ROOMS, DAY, HOUR, Site, World

WEEK = 7 * DAY
FLOOD = Criterion("risks", Level.REQUIRED, NoneOf(frozenset({"flood"})))
DRY = Said(answer={"asked": {"flood": {"name": "inondation", "level": "", "here": False}}})
WET = Said(answer={"asked": {"flood": {"name": "inondation", "level": "fort", "here": True}}})
WORK = Trip("Travail", Place("Nantes", 47.2382, -1.5603), minutes=30, level=Level.REQUIRED)


class Risks:
    """An invented service: asked about each home, it says what the test decided."""

    service = Service.RISKS
    lasts = 180 * DAY

    def __init__(self) -> None:
        self.sites = (_site(Service.RISKS), _site("risks-files"))
        self.asked: list[str] = []
        self.says: dict[str, Any] = {}  # by question. Else ``DRY``
        self.on_question: Callable[[str], object] = lambda question: None

    def questions(self, homes, trips, towns):
        return (place for home in homes if (place := place_of(home, towns)))

    def together(self, about, towns):
        return ([one] for one in about)

    async def answer(self, about, site, towns):
        (one,) = about
        await asyncio.sleep(0)
        self.asked.append(one)
        self.on_question(one)
        said = self.says.get(one, self.says.get("*", DRY))
        if isinstance(said, Exception):
            raise said
        return {one: said}


class Ways(Risks):
    """The IGN, in the same way."""

    service = Service.TRIPS

    def __init__(self) -> None:
        super().__init__()
        self.sites = (_site(Service.TRIPS),)

    def questions(self, homes, trips, towns):
        return (one for trip in trips for one in questions(trip).values())

    async def answer(self, about, site, towns):
        await super().answer(about, site, towns)
        _, latitude, longitude, minutes = about[0].split()
        around = a_square(Place("", float(latitude), float(longitude)), 0.01 * int(minutes))
        return {about[0]: Said(answer=[list(point) for point in around.points])}


def _site(key: str) -> SourceInfo:
    return SourceInfo(
        key=key, label=f"Service {key}", home=f"https://{key}.example", kinds=frozenset()
    )


class Doors:
    """What the pass needs of ``Web``: how many requests are left for today."""

    left = 300

    def site(self, info: SourceInfo) -> "Doors":
        return self

    def pages_left(self) -> int:
        return self.left


class Pass:
    """The pass, on a world whose sites are already visited."""

    def __init__(self, world: World, *services: Risks) -> None:
        self.world, self.services, self.doors = world, services, Doors()
        world.judge = rules.judge
        world.store.sources.register(
            [site.info for site in world.sites], [one for it in services for one in it.sites]
        )
        self.work = PublicPass(world.kit, self.doors, services)

    def run(self, *, after: timedelta = timedelta()) -> RunReport:
        self.world.clock.computer_sleeps(after)
        for service in self.services:
            service.asked.clear()
        return asyncio.run(self.work.run())

    def wanted(self, *, after: timedelta = timedelta()) -> bool:
        self.world.clock.computer_sleeps(after)
        return self.work.wanted()

    def state(self, key: str = Service.RISKS) -> SourceState:
        return self.world.store.sources.services()[key]


@pytest.fixture
def risks() -> Risks:
    return Risks()


@pytest.fixture
def ways() -> Ways:
    return Ways()


def place(number: int) -> dict[str, float]:
    """Somewhere in Nantes, a hundred metres from the one before."""
    return {"latitude": 47.2 + number / 1_000 + 0.00012, "longitude": -1.55012}


def spot(number: int) -> str:
    return f"{47.2 + number / 1_000:.3f} -1.550"


def sell(site: Site, *numbers: int, **states: Any) -> None:
    for number in numbers:
        site.sell(f"A{number}", **place(number), **states)


# --- What is asked -------------------------------------------------------------------------------


def test_homes_that_a_search_keeps_or_leaves_to_check_not_those_it_discards(world, site, risks):
    world.search(AT_LEAST_FOUR_ROOMS, id=1)
    sell(site, 1, rooms=5)
    sell(site, 2)
    sell(site, 3, rooms=2)
    enrich = Pass(world, risks)
    world.collect()
    assert enrich.run() == RunReport(asked=2)
    assert sorted(risks.asked) == [spot(1), spot(2)]


def test_an_answer_changes_what_the_search_concludes(world, site, risks):
    world.search(FLOOD, id=1)
    sell(site, 1, 2)
    risks.says = {spot(2): WET}
    enrich = Pass(world, risks)
    world.collect()
    assert world.outcomes("A1") == world.outcomes("A2") == {1: Outcome.TO_CHECK}
    enrich.run()
    assert world.outcomes("A1") == {1: Outcome.KEPT}
    assert world.outcomes("A2") == {1: Outcome.DISCARDED}


def test_those_that_the_user_follows_come_first(world, site, risks):
    world.search(AT_LEAST_FOUR_ROOMS, id=1)
    sell(site, 1)
    sell(site, 2, rooms=5)
    sell(site, 3, 4, rooms=2)
    enrich = Pass(world, risks)
    world.collect()
    for name, choice in (("A3", Choice.TO_CONTACT), ("A4", Choice.DISCARDED)):
        home = world.listing(name).property_id
        world.store.decisions.save(home, Decision(choice=choice, decided_at=START))
    enrich.run()
    assert risks.asked == [spot(3), spot(2), spot(1)]


def test_nothing_is_asked_twice_before_its_answer_is_old(world, site, risks):
    sell(site, 1)
    enrich = Pass(world, risks)
    world.collect()
    assert enrich.run().asked == 1
    assert enrich.run(after=179 * DAY).asked == 0
    assert enrich.run(after=DAY).asked == 1
    assert risks.asked == [spot(1)]


def test_what_was_never_asked_comes_before_what_is_old(world, site, risks):
    sell(site, 1)
    enrich = Pass(world, risks)
    world.collect()
    enrich.run()
    sell(site, 2)
    world.collect(after=181 * DAY)
    enrich.run()
    assert risks.asked == [spot(2), spot(1)]


def test_the_oldest_answer_is_asked_again_first(world, site, risks, monkeypatch):
    enrich = Pass(world, risks)
    for number in (1, 2):
        sell(site, number)
        world.collect(after=DAY)
        enrich.run()
    monkeypatch.setattr("scout.search.steps.enriching.AT_ONCE", 1)
    enrich.run(after=200 * DAY)
    assert risks.asked == [spot(1)]


def test_a_listing_withdrawn_no_longer_says_where_its_home_is(world, site, risks):
    """Nor to the judge: asked about elsewhere, the home would wait for its answer for ever."""
    world.search(FLOOD, id=1)
    sell(site, 1)
    site.sell("B1")
    enrich = Pass(world, risks)
    world.collect()
    gone, left = world.listing("A1"), world.listing("B1")
    world.store.homes.settle(gone, left, Comparison(Likeness.SAME), Judge.USER, START)
    world.store.listings.withdraw([gone.id], START)
    enrich.run()
    assert risks.asked == ["44109"]
    assert world.outcomes("B1") == {1: Outcome.KEPT}


def test_a_pass_asks_so_much_and_the_next_one_goes_on(world, site, risks, monkeypatch):
    monkeypatch.setattr("scout.search.steps.enriching.AT_ONCE", 3)
    monkeypatch.setattr("scout.search.steps.enriching._HOMES", 2)  # read two by two
    sell(site, *range(1, 8))
    enrich = Pass(world, risks)
    world.collect()
    asked = []
    for count in (3, 3, 1, 0):
        assert enrich.run().asked == count
        asked += risks.asked
    assert sorted(asked) == [spot(number) for number in range(1, 8)]
    assert AT_ONCE == 100


# --- The ways to what counts ---------------------------------------------------------------------


def test_a_way_that_nobody_knows_is_asked_at_once(world, ways):
    enrich = Pass(world, ways)
    enrich.run()
    assert not enrich.wanted()
    world.search(trips=(WORK,), id=1)
    assert enrich.wanted()
    assert enrich.run().asked == len(questions(WORK))
    assert ways.asked == list(questions(WORK).values())
    assert not enrich.wanted()


def test_once_it_is_known_the_sites_are_to_be_visited(world, ways, risks, site):
    """A search may have been waiting for it: the loop judges again, then goes and looks."""
    enrich = Pass(world, ways, risks)
    sell(site, 1)
    world.collect()
    enrich.run()
    assert world.store.controls.waiting() == []
    world.search(trips=(WORK,), id=1)
    enrich.run()
    assert [one.kind for one in world.store.controls.waiting()] == [ControlKind.SEARCH_CHANGED]


def test_the_way_of_a_stopped_search_is_not_asked_but_kept(world, ways):
    enrich = Pass(world, ways)
    world.search(trips=(WORK,), id=1)
    enrich.run()
    world.search(trips=(WORK,), id=1, active=False)
    assert not enrich.wanted(after=DAY)
    forget_trips(world.kit)
    assert world.store.public.asked(Service.TRIPS).keys() == set(questions(WORK).values())


def test_the_address_of_a_trip_that_no_search_has_any_more_goes(world, ways):
    other = Trip("Famille", Place("Angers", 47.4784, -0.5632))
    enrich = Pass(world, ways)
    world.search(trips=(WORK, other), id=1)
    enrich.run()
    world.search(trips=(other,), id=1)
    forget_trips(world.kit)
    assert world.store.public.asked(Service.TRIPS).keys() == set(questions(other).values())


# --- When ----------------------------------------------------------------------------------------


def test_homes_are_looked_at_every_quarter_of_an_hour(world, risks):
    enrich = Pass(world, risks)
    assert enrich.wanted()  # Scout has just started
    enrich.run()
    assert not enrich.wanted(after=EVERY - timedelta(minutes=1))
    assert enrich.wanted(after=timedelta(minutes=1))


def test_without_a_search_there_is_nothing_to_look_at(world, risks):
    world.search(id=1, active=False)
    assert not Pass(world, risks).wanted()


@pytest.mark.parametrize("why", ["turned off", "paused", "enough for today"])
def test_a_service_that_cannot_be_asked_is_not(world, site, ways, risks, why):
    world.search(trips=(WORK,), id=1)
    enrich = Pass(world, ways, risks)
    sell(site, 1)
    world.collect()
    now = world.clock.now()
    match why:
        case "turned off":
            for key in (Service.TRIPS, Service.RISKS):
                world.store.sources.enable(key, enabled=False)
        case "paused":
            for key in (Service.TRIPS, Service.RISKS):
                world.store.sources.refused(key, now, now + DAY, "Non.")
        case "enough for today":
            enrich.doors.left = 0
    assert enrich.run() == RunReport()
    assert ways.asked == risks.asked == []
    assert not enrich.wanted()  # not even for a way that nobody knows


# --- What goes wrong -----------------------------------------------------------------------------


def test_a_service_that_does_not_answer_is_left_alone_for_an_hour(world, site, ways, risks):
    world.search(trips=(WORK,), id=1)
    sell(site, 1, 2)
    enrich = Pass(world, ways, risks)
    world.collect()
    risks.says = {"*": SiteUnreachableError("Ce site ne répond pas.")}
    report = enrich.run()
    assert report.errors == ("Service risks : ce site ne répond pas.",)
    assert report.asked == len(questions(WORK))  # the other one goes on
    assert len(risks.asked) == 1
    assert enrich.state().status is SourceStatus.UNREACHABLE
    assert enrich.state().problem == "Ce site ne répond pas."
    assert enrich.state(Service.TRIPS).status is SourceStatus.WORKING
    risks.says = {}
    assert enrich.run(after=timedelta(minutes=59)).asked == 0
    assert enrich.run(after=timedelta(minutes=1)).asked == 2
    assert (enrich.state().status, enrich.state().problem) == (SourceStatus.WORKING, None)


@pytest.fixture
def waits(world, monkeypatch) -> list[float]:
    """The seconds that a pass waits for, which take no time here."""
    seconds: list[float] = []

    async def sleep(length: float) -> None:
        seconds.append(length)
        world.clock.computer_sleeps(timedelta(seconds=length))

    monkeypatch.setattr(world.clock, "sleep", sleep)
    return seconds


@pytest.mark.parametrize("times", [1, 2, 3, 4])
def test_a_service_closed_for_a_moment_is_asked_the_same_again(world, site, risks, waits, times):
    """One of the machines of Géorisques was being repaired for days: one answer in two."""
    sell(site, 1, 2)
    enrich = Pass(world, risks)
    world.collect()
    risks.on_question = lambda one: risks.says.update(
        {"*": ServiceClosedError(CLOSED) if len(risks.asked) <= times else DRY}
    )
    assert enrich.run() == RunReport(asked=2)
    assert waits == [5, 10, 20, 40][:times]
    assert len({*risks.asked[: times + 1]}) == 1 and len(risks.asked) == times + 2
    assert (enrich.state().status, enrich.state().problem) == (SourceStatus.WORKING, None)


def test_a_service_closed_for_longer_is_left_alone_for_an_hour(world, site, risks, waits):
    sell(site, 1, 2)
    enrich = Pass(world, risks)
    world.collect()
    risks.says = {"*": ServiceClosedError(CLOSED)}
    assert enrich.run().errors == ("Service risks : " + CLOSED[0].lower() + CLOSED[1:],)
    assert (waits, len(risks.asked), len({*risks.asked})) == ([5, 10, 20, 40], 5, 1)
    assert enrich.state().status is SourceStatus.UNREACHABLE
    assert enrich.run(after=timedelta(minutes=58)).asked == 0
    risks.says = {}
    assert enrich.run(after=timedelta(minutes=2)).asked == 2


def test_a_service_closed_too_often_leaves_the_rest_to_the_next_pass(world, site, risks, waits):
    """Else a hundred homes would take an hour. It is not in trouble: it answers in the end."""
    sell(site, *range(1, 21))
    enrich = Pass(world, risks)
    world.collect()
    risks.on_question = lambda one: risks.says.update(
        {"*": DRY if len(risks.asked) % 4 == 0 else ServiceClosedError(CLOSED)}
    )
    first = enrich.run()
    assert first == RunReport(asked=9)
    assert sum(waits) == 9 * (5 + 10 + 20)
    assert enrich.state().status is SourceStatus.WORKING
    assert enrich.run(after=EVERY) == RunReport(asked=9)
    assert enrich.run(after=EVERY) == RunReport(asked=2)


def test_the_trips_of_a_search_wait_for_no_other_service(world, site, ways, risks, monkeypatch):
    """« Une minute environ par adresse », even while Géorisques is being asked again."""
    sell(site, 1)
    enrich = Pass(world, ways, risks)
    world.collect()
    world.search(FLOOD, trips=(WORK,), id=1)

    async def until_the_loop_is_told(length: float) -> None:
        async with asyncio.timeout(20):
            while not world.store.controls.waiting():  # noqa: ASYNC110, a thread writes it
                await asyncio.sleep(0.001)

    monkeypatch.setattr(world.clock, "sleep", until_the_loop_is_told)
    risks.on_question = lambda one: risks.says.update(
        {"*": ServiceClosedError(CLOSED) if len(risks.asked) == 1 else WET}
    )
    assert enrich.run().asked == len(questions(WORK)) + 1
    assert world.outcomes("A1") == {1: Outcome.DISCARDED}, "judged with what came after the trips"
    assert [one.kind for one in world.store.controls.waiting()] == [ControlKind.SEARCH_CHANGED]


def test_what_it_gave_before_it_failed_is_kept(world, site, risks):
    sell(site, 1, 2, 3)
    enrich = Pass(world, risks)
    world.collect()
    risks.on_question = lambda question: risks.says.update(
        {"*": SiteUnreachableError("Ce site ne répond pas.")} if len(risks.asked) == 2 else {}
    )
    assert enrich.run().asked == 1
    assert len(world.store.public.asked(Service.RISKS)) == 1


def test_a_refusal_already_noted_by_the_door_stays_as_it_is(world, site, risks):
    sell(site, 1)
    enrich = Pass(world, risks)
    world.collect()
    now = world.clock.now()
    risks.on_question = lambda question: world.store.sources.refused(
        Service.RISKS, now, now + WEEK, "Refus."
    )
    risks.says = {"*": SiteRefusedError("Refus. Scout le laisse tranquille.")}
    enrich.run()
    state = enrich.state()
    assert (state.status, state.problem) == (SourceStatus.PAUSED, "Refus.")
    assert (state.paused_until, state.refusals) == (now + WEEK, 1)


def test_the_refusal_of_its_other_site_shows_on_the_service(world, site, risks):
    sell(site, 1)
    enrich = Pass(world, risks)
    world.collect()
    risks.says = {"*": SiteRefusedError("Refus. Scout le laisse tranquille.")}
    enrich.run()
    state = enrich.state()
    assert state.status is SourceStatus.UNREACHABLE
    assert state.problem == "Refus. Scout le laisse tranquille."


def test_a_service_closed_to_robots_is_left_alone_for_a_day(world, site, risks):
    sell(site, 1)
    enrich = Pass(world, risks)
    world.collect()
    risks.says = {"*": PageClosedError("Fermée aux robots.")}
    (error,) = enrich.run().errors
    assert "de ne pas l'interroger" in error
    assert enrich.state().status is SourceStatus.PAUSED
    risks.says = {}
    assert enrich.run(after=23 * HOUR).asked == 0
    assert enrich.run(after=HOUR).asked == 1


VAIN = [SiteChangedError("Changé."), PageGoneError("Partie."), KeyError("a defect of Scout")]


@pytest.mark.parametrize("trouble", VAIN)
def test_one_question_without_an_answer_holds_nobody_up(world, site, risks, trouble):
    sell(site, 1, 2, 3)
    enrich = Pass(world, risks)
    world.collect()
    risks.says = {spot(3): trouble}
    assert enrich.run() == RunReport(asked=2)
    assert world.store.public.problems(Service.RISKS, risks.asked) == {spot(3): NO_ANSWER}
    assert enrich.state().status is SourceStatus.WORKING
    risks.says = {}
    assert enrich.run(after=6 * DAY).asked == 0
    assert enrich.run(after=DAY).asked == 1
    assert world.store.public.problems(Service.RISKS, risks.asked) == {}


@pytest.mark.parametrize("trouble", VAIN)
def test_three_of_them_and_it_is_the_service_that_has_changed(world, site, risks, trouble):
    sell(site, 1, 2, 3, 4)
    enrich = Pass(world, risks)
    world.collect()
    risks.says = {"*": trouble}
    (error,) = enrich.run().errors
    assert error.startswith("Service risks : ce service a changé ses réponses")
    assert len(risks.asked) == 3
    assert enrich.state().status is SourceStatus.CHANGED
    enrich.run(after=HOUR)
    assert len(risks.asked) == 1
    assert enrich.state().status is SourceStatus.CHANGED


def test_they_are_counted_over_several_passes(world, site, risks):
    enrich = Pass(world, risks)
    risks.says = {"*": SiteChangedError("Changé.")}
    for number, status in ((1, SourceStatus.NEW), (2, SourceStatus.NEW), (3, SourceStatus.CHANGED)):
        sell(site, number)
        world.collect()
        enrich.run()
        assert enrich.state().status is status
    risks.says = {}
    sell(site, 4)
    world.collect()
    assert enrich.run(after=HOUR) == RunReport(asked=1)
    assert (enrich.state().status, enrich.state().unreadable) == (SourceStatus.WORKING, 0)


SILENCE = "Service risks : ce service ne répond pas."


@pytest.mark.parametrize("odd", [1, 2, 3])
def test_a_question_that_makes_the_service_fail_holds_nobody_up(world, site, risks, odd):
    """It comes last, then waits for a week as the others that have no answer."""
    sell(site, 1, 2, 3)
    enrich = Pass(world, risks)
    world.collect()
    risks.says = {spot(odd): SiteUnreachableError("Ce service ne répond pas.")}
    first = enrich.run()
    assert first.errors == (SILENCE,)
    assert risks.asked[-1] == spot(odd)
    assert enrich.run(after=HOUR) == RunReport(asked=2 - first.asked)
    assert risks.asked[-1] == spot(odd)
    assert (enrich.state().status, enrich.state().problem) == (SourceStatus.WORKING, None)
    assert world.store.public.problems(Service.RISKS, risks.asked) == {spot(odd): NO_ANSWER}
    assert enrich.run(after=6 * DAY).asked == 0
    assert (enrich.run(after=DAY).asked, risks.asked) == (0, [spot(odd)])
    assert enrich.state().status is SourceStatus.WORKING
    risks.says.clear()
    assert enrich.run(after=7 * DAY).asked == 1


def test_a_question_answered_at_last_is_like_the_others(world, site, risks):
    """The service was out of order: nothing is held against the question."""
    sell(site, 1, 2)
    enrich = Pass(world, risks)
    world.collect()
    silent = SiteUnreachableError("Ce service ne répond pas.")
    risks.on_question = lambda one: risks.says.update({one: silent if risks.asked[1:] else DRY})
    assert enrich.run() == RunReport(asked=1, errors=(SILENCE,))
    risks.on_question = lambda one: risks.says.update({one: DRY})
    (first,) = {spot(1), spot(2)} - {*risks.asked[1:]}
    assert enrich.run(after=HOUR) == RunReport(asked=1)
    assert enrich.run(after=180 * DAY - HOUR) == RunReport(asked=1)
    assert risks.asked == [first]
    risks.on_question = lambda one: risks.says.update({one: silent})
    assert enrich.run(after=HOUR).errors == (SILENCE,)


def test_the_same_question_to_another_service_is_not_its_own(world, site, risks):
    """A town may be asked about by two of them."""
    files, silent = Risks(), SiteUnreachableError("Ce service ne répond pas.")
    files.service, files.sites = Service.SALES, (_site(Service.SALES),)
    sell(site, 1, 2)
    enrich = Pass(world, risks, files)
    world.collect()
    world.store.sources.enable(Service.SALES, enabled=False)
    risks.on_question = lambda one: risks.says.update({one: silent if risks.asked[1:] else DRY})
    assert enrich.run().errors == (SILENCE,)
    world.store.sources.enable(Service.SALES, enabled=True)
    risks.on_question = files.on_question  # none: it fails at the same one again
    files.says = {risks.asked[1]: silent}
    (error,) = enrich.run(after=HOUR).errors
    assert error == "Service sales : ce service ne répond pas."


def test_a_service_that_fails_at_every_question_is_what_fails(world, site, risks):
    """However many times: nothing is said of the questions."""
    sell(site, 1, 2)
    enrich = Pass(world, risks)
    world.collect()
    risks.says = {"*": SiteUnreachableError("Ce service ne répond pas.")}
    asked = []
    for _ in range(4):
        assert enrich.run(after=HOUR).errors == (SILENCE,)
        asked += risks.asked
    assert len(asked) == 4
    assert {*asked} == {spot(1), spot(2)}
    assert enrich.state().status is SourceStatus.UNREACHABLE
    assert world.store.public.asked(Service.RISKS) == {}


def test_a_refusal_is_never_the_fault_of_a_question(world, site, risks):
    sell(site, 1, 2)
    enrich = Pass(world, risks)
    world.collect()
    risks.says = {spot(1): SiteRefusedError("Ce service refuse Scout.")}
    for _ in range(2):
        assert enrich.run(after=8 * DAY).errors == ("Service risks : ce service refuse Scout.",)
    assert risks.asked == [spot(1)]
    assert world.store.public.asked(Service.RISKS).keys() == {spot(2)}


def test_an_answer_in_between_and_the_count_starts_again(world, site, risks):
    """Two in vain, an answer, two in vain: then a third one, and it has changed."""
    vain = SiteChangedError("Changé.")
    risks.on_question = lambda one: risks.says.update({one: vain if len(risks.asked) != 3 else DRY})
    sell(site, 1, 2, 3, 4, 5)
    enrich = Pass(world, risks)
    world.collect()
    assert enrich.run() == RunReport(asked=1)
    assert len(risks.asked) == 5
    assert (enrich.state().status, enrich.state().unreadable) == (SourceStatus.WORKING, 2)
    sell(site, 6)
    world.collect()
    enrich.run()
    assert enrich.state().status is SourceStatus.CHANGED


def test_the_limit_of_the_day_is_no_trouble(world, site, risks):
    sell(site, 1, 2)
    enrich = Pass(world, risks)
    world.collect()
    risks.on_question = lambda question: risks.says.update(
        {"*": DailyLimitError("Assez pour aujourd'hui.")} if len(risks.asked) == 2 else {}
    )
    assert enrich.run() == RunReport(asked=1)
    assert enrich.state().status is SourceStatus.WORKING
    assert enrich.state().problem is None


def test_a_reason_given_by_the_service_is_an_answer(world, site, risks):
    sell(site, 1)
    enrich = Pass(world, risks)
    world.collect()
    risks.says = {"*": Said(problem="Rien de publié ici.")}
    assert enrich.run() == RunReport(asked=1)
    assert enrich.state().unreadable == 0
    assert world.store.public.problems(Service.RISKS, [spot(1)]) == {spot(1): "Rien de publié ici."}


def test_a_trouble_of_the_base_is_not_that_of_the_service(world, site, risks):
    sell(site, 1)
    enrich = Pass(world, risks)
    world.collect()
    risks.says = {"*": StoreError("Disque plein.")}
    with pytest.raises(StoreError, match="Disque plein"):
        enrich.run()
    assert enrich.state().status is SourceStatus.NEW


def test_the_address_of_a_relative_is_not_in_the_log(world, ways, caplog):
    world.search(trips=(WORK,), id=1)
    enrich = Pass(world, ways)
    ways.says = {"*": SiteChangedError("Changé.")}
    enrich.run()
    assert "in vain" in caplog.text
    assert "47.2" not in caplog.text
    assert "Travail" not in caplog.text


def test_a_pass_that_is_cut_keeps_what_was_answered(world, site, risks):
    """The answer that comes at that very moment included."""
    sell(site, 1, 2, 3)
    enrich = Pass(world, risks)
    world.collect()

    async def cut() -> None:
        running = asyncio.ensure_future(enrich.work.run())
        risks.on_question = lambda question: len(risks.asked) == 2 and running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    asyncio.run(cut())
    assert len(world.store.public.asked(Service.RISKS)) == 2
    risks.on_question = lambda question: None
    assert enrich.run().asked == 1
