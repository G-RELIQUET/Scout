"""What the public services said is kept, and never lost to a try that gave nothing."""

import sqlite3
from contextlib import closing
from datetime import date, timedelta

import pytest

from scout.core.criteria import MINUTES, Place, Trip
from scout.core.errors import StoreError
from scout.core.geo import Towns, load_towns
from scout.core.listing import Facts, Kind, Risk
from scout.core.market import Sales
from scout.core.public import Known, Said, Service
from scout.core.risks import Danger, Dangers
from scout.core.travel import address_of, questions
from scout.store import Store
from scout.store.public import Asked, PublicAnswers
from tests.fakes import START, a_square

LATER = START + timedelta(days=30)
NANTES, ANGERS = "44109", "49007"
SALES = Sales(date(2024, 7, 1), date(2026, 6, 30), {Kind.HOUSE: ((300_000, 100),)})
REPORT = {
    "asked": {
        "flood": {"name": "inondation", "level": "présent", "here": True},
        "clay": {"name": "sols argileux", "level": "", "here": None},
    },
    "others": [{"name": "radon", "level": "faible", "here": True}],
    "whole_town": True,
    "page": "https://exemple.fr/rapport",
}
WORK = Trip("Travail", Place("Nantes", 47.2316, -1.5483))
CLOSED = "Le service des ventes ne répond pas."


@pytest.fixture
def path(tmp_path):
    return tmp_path / "scout.db"


@pytest.fixture
def public(path) -> PublicAnswers:
    return Store.open(path).public


@pytest.fixture(scope="module")
def towns() -> Towns:
    return load_towns()


def way(trip: Trip) -> dict[str, Said]:
    """Every outline of this trip, as the IGN draws them: 0.01° a minute."""
    return {
        one: Said(answer=[list(point) for point in a_square(trip.to, 0.01 * minutes).points])
        for minutes, one in questions(trip).items()
    }


# --- Answers --------------------------------------------------------------------------------------


def test_nothing_is_known_of_what_was_not_asked(public):
    assert public.asked(Service.SALES) == {}
    assert public.sales([NANTES]) == {}


def test_an_answer_is_kept_with_its_day(public):
    public.keep(
        Service.SALES, {NANTES: Said(answer=SALES.to_plain(), dated=date(2026, 6, 30))}, START
    )
    assert public.sales([NANTES, ANGERS]) == {NANTES: SALES}
    assert public.asked(Service.SALES) == {
        NANTES: Asked(tried_at=START, answered_at=START, dated=date(2026, 6, 30))
    }
    # Each service has its own questions, even in the same words.
    assert public.asked(Service.RISKS) == {}
    assert public.dangers([NANTES]) == {}


def test_a_question_without_an_answer_says_why(public):
    public.keep(Service.SALES, {NANTES: Said(problem="Aucune vente.")}, START)
    assert public.sales([NANTES]) == {}
    assert public.problems(Service.SALES, [NANTES, ANGERS]) == {NANTES: "Aucune vente."}
    assert public.asked(Service.SALES) == {NANTES: Asked(tried_at=START, problem="Aucune vente.")}


@pytest.mark.parametrize("by", ["keep", "failed"])
def test_a_try_that_gives_nothing_leaves_the_answer_before_it(public, by):
    public.keep(
        Service.SALES, {NANTES: Said(answer=SALES.to_plain(), dated=date(2026, 6, 30))}, START
    )
    if by == "keep":
        public.keep(Service.SALES, {NANTES: Said(problem=CLOSED)}, LATER)
    else:
        public.failed(Service.SALES, [NANTES], CLOSED, LATER)
    assert public.sales([NANTES]) == {NANTES: SALES}
    assert public.asked(Service.SALES) == {
        NANTES: Asked(tried_at=LATER, answered_at=START, dated=date(2026, 6, 30), problem=CLOSED)
    }


def test_a_new_answer_takes_the_place_of_the_one_before(public):
    public.keep(Service.SALES, {NANTES: Said(answer=SALES.to_plain())}, START)
    assert public.sales([NANTES]) == {NANTES: SALES}
    more = Sales(SALES.since, date(2026, 12, 31), {})
    public.keep(
        Service.SALES, {NANTES: Said(answer=more.to_plain(), dated=date(2026, 12, 31))}, LATER
    )
    assert public.sales([NANTES]) == {NANTES: more}
    asked = public.asked(Service.SALES)[NANTES]
    assert (asked.answered_at, asked.dated, asked.problem) == (LATER, date(2026, 12, 31), None)


def test_an_answer_that_no_longer_speaks_of_a_day_loses_the_former_one(public):
    public.keep(Service.RISKS, {NANTES: Said(answer=REPORT, dated=date(2026, 1, 1))}, START)
    public.keep(Service.RISKS, {NANTES: Said(answer=REPORT)}, LATER)
    assert public.asked(Service.RISKS)[NANTES].dated is None


def test_the_other_program_sees_a_new_answer(path):
    """The loop writes, the dashboard has already read the former one."""
    loop, dashboard = Store.open(path).public, Store.open(path).public
    loop.keep(Service.SALES, {NANTES: Said(answer=SALES.to_plain())}, START)
    assert dashboard.sales([NANTES]) == {NANTES: SALES}
    more = Sales(SALES.since, date(2026, 12, 31), {})
    loop.keep(Service.SALES, {NANTES: Said(answer=more.to_plain())}, LATER)
    assert dashboard.sales([NANTES]) == {NANTES: more}
    loop.forget(Service.SALES, [])
    assert dashboard.sales([NANTES]) == {}


def test_an_answer_is_read_once(public):
    """An outline has thousands of points, and a page may show fifty homes."""
    public.keep(Service.TRIPS, {"a": Said(answer=[1]), "b": Said(answer=[2])}, START)
    read = []

    def note(answer):
        read.append(answer)
        return answer

    for _ in range(3):
        assert public.answers(Service.TRIPS, ["a", "b"], note) == {"a": [1], "b": [2]}
    assert sorted(read) == [[1], [2]]


def test_an_answer_from_another_version_is_told(path, public):
    public.keep(Service.SALES, {NANTES: Said(answer={"homes": 3})}, START)
    with pytest.raises(StoreError, match="autre version"):
        public.sales([NANTES])


def test_only_the_questions_asked_for(public):
    public.failed(Service.SALES, [NANTES, ANGERS], CLOSED, START)
    assert public.asked(Service.SALES, [ANGERS, "75101"]).keys() == {ANGERS}
    assert public.asked(Service.SALES, []) == {}
    assert public.asked(Service.SALES).keys() == {NANTES, ANGERS}


# --- What each service says ----------------------------------------------------------------------


def test_the_risks_of_a_place(public):
    public.keep(Service.RISKS, {NANTES: Said(answer=REPORT)}, START)
    assert public.dangers([NANTES]) == {
        NANTES: Dangers(
            asked={
                Risk.FLOOD: Danger("inondation", "présent", True),
                Risk.CLAY: Danger("sols argileux", "", None),
            },
            others=(Danger("radon", "faible", True),),
            whole_town=True,
            page="https://exemple.fr/rapport",
        )
    }


def test_a_trip_is_measured_once_all_its_answers_are_there(public):
    said = way(WORK)
    last = questions(WORK)[MINUTES[-1]]
    public.keep(Service.TRIPS, {one: it for one, it in said.items() if one != last}, START)
    assert public.reaches([WORK]) == {}
    public.keep(Service.TRIPS, {last: said[last]}, START)
    reach = public.reaches([WORK])[address_of(WORK)]
    assert reach.minutes(47.2316, -1.5483 + 0.12) == 15


def test_all_that_is_known_around_some_homes(public, towns):
    public.keep(Service.SALES, {NANTES: Said(answer=SALES.to_plain())}, START)
    public.keep(Service.RISKS, {NANTES: Said(answer=REPORT), ANGERS: Said(answer=REPORT)}, START)
    public.keep(Service.TRIPS, way(WORK), START)
    home = Facts(kind=Kind.HOUSE, price=300_000, living_area=100, city="Nantes", postcode="44000")
    found = public.about([home, Facts()], [WORK], towns)
    assert found.sales == {NANTES: SALES}
    assert found.dangers.keys() == {NANTES}
    assert found.reaches.keys() == {address_of(WORK)}
    assert public.about([], [], towns) == Known()


# --- What goes ------------------------------------------------------------------------------------


def test_the_address_of_a_trip_that_no_search_has_any_more_goes(path, public):
    other = Trip("Famille", Place("Angers", 47.4784, -0.5632))
    public.keep(Service.TRIPS, way(WORK) | way(other), START)
    public.keep(Service.SALES, {NANTES: Said(answer=SALES.to_plain())}, START)
    assert public.reaches([WORK, other]).keys() == {address_of(WORK), address_of(other)}
    public.forget(Service.TRIPS, questions(WORK).values())
    assert public.reaches([WORK, other]).keys() == {address_of(WORK)}
    assert public.sales([NANTES]) == {NANTES: SALES}
    with closing(sqlite3.connect(path)) as base:
        kept = base.execute("SELECT count(*) FROM public_answers WHERE about LIKE '%47.47840%'")
        assert kept.fetchone() == (0,)
