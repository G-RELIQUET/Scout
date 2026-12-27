"""The homes of a search on a map, with the places that count and how far each one reaches."""

import itertools
from datetime import timedelta

import pytest

from scout.core.criteria import Criterion, Level, Place, TravelMode, Trip, Within
from scout.core.decision import Choice, Decision
from scout.core.public import Said, Service
from scout.core.travel import questions
from scout.core.verdict import Outcome, Verdict
from scout.dashboard.api import map as api
from tests.fakes import START, a_search, a_square

DISCARDED = Verdict(Outcome.DISCARDED, ())
TO_CHECK = Verdict(Outcome.TO_CHECK, ())
HERE = {"latitude": 47.231612, "longitude": -1.548334}
WORK = Trip("Travail", Place("Nantes", 47.2382, -1.5603), minutes=30, level=Level.REQUIRED)
FAMILY = Trip("Famille", Place("Angers", 47.4784, -0.5632), TravelMode.WALK)


@pytest.fixture
def seen(client, search_id):
    """The map of the search."""

    def ask(search: int = search_id) -> dict:
        response = client.get("/api/map", params={"search_id": search})
        assert response.status_code == 200, response.text
        return response.json()

    return ask


@pytest.fixture
def look_for(store, search_id):
    """What the search asks for, from now on."""

    def save(*criteria: Criterion, trips: tuple[Trip, ...] = ()) -> None:
        store.searches.save(a_search(*criteria, trips=trips, id=search_id), START)

    return save


@pytest.fixture
def decide(store):
    """What the user makes of a home. Each choice comes a minute after the one before."""
    moments = itertools.count()

    def save(home: int, choice: Choice) -> None:
        moment = START + timedelta(minutes=next(moments))
        store.decisions.save(home, Decision(choice=choice, decided_at=moment))

    return save


@pytest.fixture
def answered(store):
    """The IGN has drawn how far one comes from in so many minutes: 0.01° for each."""

    def draw(trip: Trip) -> None:
        said = {
            one: Said(answer=[list(point) for point in a_square(trip.to, 0.01 * minutes).points])
            for minutes, one in questions(trip).items()
        }
        store.public.keep(Service.TRIPS, said, START)

    return draw


def ids(found: dict) -> list[int]:
    return [home["id"] for home in found["homes"]]


# --- The homes ------------------------------------------------------------------------------------


def test_a_home_is_shown_with_what_tells_it_from_the_others(add, seen):
    home = add(**HERE, price=300_000, living_area=112.0, rooms=5)
    assert seen() == {
        "homes": [
            {
                "id": home,
                "title": "Maison inventée",
                "price": 300_000,
                "living_area": 112.0,
                "spot": {
                    "latitude": 47.231612,
                    "longitude": -1.548334,
                    "around": 0,
                    "says": "Position donnée par l'annonce. Elle peut être à une rue près.",
                },
                "tab": "new",
                "outcome": "kept",
                "choice": None,
                "online": True,
            }
        ],
        "nowhere": 0,
        "hidden": 0,
        "pins": [],
        "areas": [],
    }


def test_what_the_user_follows_then_what_is_left_to_sort(add, decide, seen):
    followed = [add() for _ in range(3)]
    stock, new = add(stock=True, verdict=TO_CHECK), add()
    for home, choice in zip(
        followed, (Choice.TO_CONTACT, Choice.VISIT_PLANNED, Choice.VISITED), strict=True
    ):
        decide(home, choice)
    found = seen()
    assert ids(found) == [*reversed(followed), new, stock]
    assert [(home["tab"], home["choice"]) for home in found["homes"]] == [
        (None, "visited"),
        (None, "visit_planned"),
        (None, "to_contact"),
        ("new", None),
        ("stock", None),
    ]
    assert [home["outcome"] for home in found["homes"][3:]] == ["kept", "to_check"]


def test_neither_what_scout_discards_nor_what_the_user_gave_up(add, decide, seen):
    add(verdict=DISCARDED)
    decide(add(), Choice.GIVEN_UP)
    decide(add(), Choice.DISCARDED)
    found = seen()
    assert (found["homes"], found["nowhere"], found["hidden"]) == ([], 0, 0)


def test_a_home_that_is_followed_for_another_search(add, decide, store, seen):
    home = add(verdict=None)
    decide(home, Choice.TO_CONTACT)
    ((shown),) = seen()["homes"]
    assert (shown["id"], shown["outcome"]) == (home, None)


def test_a_home_that_is_followed_stays_once_sold(add, decide, store, seen):
    home = add()
    decide(home, Choice.VISITED)
    assert seen()["homes"][0]["online"] is True
    store.listings.withdraw([store.board.estate(home).listings[0].id], START)
    assert [(one["id"], one["online"]) for one in seen()["homes"]] == [(home, False)]


def test_a_home_whose_town_is_not_sure_is_counted_beside(add, seen):
    known = add()
    add(city=None, postcode=None, insee=None)
    found = seen()
    assert (ids(found), found["nowhere"]) == ([known], 1)


def test_beyond_so_many_homes_the_others_are_counted(add, decide, seen, monkeypatch):
    monkeypatch.setattr(api, "MOST", 3)
    followed, first, last = add(), add(), add()
    decide(followed, Choice.TO_CONTACT)
    add(verdict=DISCARDED)
    add(city=None, postcode=None, insee=None)
    found = seen()
    assert ids(found)[0] == followed, "what the user follows is never left out first"
    assert len(ids(found)) == 2 and set(ids(found)) <= {followed, first, last}
    assert (found["nowhere"], found["hidden"]) == (1, 1)


def test_a_search_that_is_gone(client, search_id):
    response = client.get("/api/map", params={"search_id": search_id + 1})
    assert response.status_code == 404
    assert response.json()["message"] == ("Cette recherche n'existe plus. Choisissez-en une autre.")
    assert client.get("/api/map").status_code == 422


# --- Where it looks -------------------------------------------------------------------------------


def test_each_place_that_counts_is_on_the_map(look_for, seen):
    look_for(trips=(WORK, FAMILY))
    assert seen()["pins"] == [
        {"name": "Travail", "latitude": 47.2382, "longitude": -1.5603, "time": None},
        {"name": "Famille", "latitude": 47.4784, "longitude": -0.5632, "time": None},
    ]


def test_how_far_around_a_place_the_search_goes(look_for, seen):
    around = Within(Place("Nantes", 47.2382, -1.5603), 12.5)
    for level in (Level.REQUIRED, Level.WISHED):
        look_for(Criterion("radius", level, around))
        assert seen()["areas"] == [
            {
                "name": "12,5\u00a0km autour de Nantes",
                "circle": {"latitude": 47.2382, "longitude": -1.5603, "meters": 12_500},
                "outline": None,
            }
        ]
    look_for(Criterion("radius", Level.IGNORED, around))
    assert seen()["areas"] == []


def test_from_how_far_one_comes_in_time(look_for, answered, seen):
    look_for(trips=(WORK, FAMILY))
    assert seen()["areas"] == [], "the IGN has not answered yet"
    answered(WORK)
    answered(FAMILY)
    ((area),) = seen()["areas"]
    assert (area["name"], area["circle"]) == ("Travail : 30\u00a0min en voiture au plus", None)
    corners = [[round(x, 4), round(y, 4)] for x, y in area["outline"]]
    assert corners == [
        [46.9382, -1.8603],
        [46.9382, -1.2603],
        [47.5382, -1.2603],
        [47.5382, -1.8603],
    ]


def test_a_time_that_is_only_shown_draws_nothing(look_for, answered, seen):
    look_for(trips=(Trip("Travail", WORK.to, minutes=30),))
    answered(WORK)
    assert seen()["areas"] == []
