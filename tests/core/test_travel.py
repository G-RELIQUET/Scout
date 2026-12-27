"""How long it takes to come to a place that counts: outlines, margins, and doubts."""

import math

import pytest

from scout.core.criteria import MINUTES, Level, Place, TravelMode, Trip
from scout.core.geo import Towns, load_towns
from scout.core.listing import Facts
from scout.core.travel import (
    Outline,
    Reach,
    Ride,
    address_of,
    questions,
    reaches,
    ride_of,
)
from tests.fakes import a_reach, a_square

CENTRE = Place("Nantes", 47.2316, -1.5483)
WORK = Trip("Travail", CENTRE, minutes=30, level=Level.REQUIRED)


@pytest.fixture(scope="module")
def towns() -> Towns:
    return load_towns()


# --- Outlines -------------------------------------------------------------------------------


def a_ring(sides: int, radius: float) -> list[tuple[float, float]]:
    """Longitude, then latitude, as in GeoJSON."""
    turns = [2 * math.pi * side / sides for side in range(sides)]
    return [(-1.5 + radius * math.cos(turn), 47.2 + radius * math.sin(turn)) for turn in turns]


def test_an_outline_holds_what_is_inside():
    outline = Outline.of(a_ring(90, 0.5))
    assert outline.holds(47.2, -1.5)
    assert outline.holds(47.65, -1.5)
    assert not outline.holds(47.75, -1.5)
    assert not outline.holds(47.2, -0.9)
    assert not outline.holds(60, 10)


def test_a_place_in_a_hollow_is_outside():
    """A river without a bridge cuts deep into the outline."""
    horseshoe = [(0, 0), (3, 0), (3, 3), (2, 3), (2, 1), (1, 1), (1, 3), (0, 3)]
    outline = Outline.of(horseshoe)
    assert outline.holds(2, 0.5) and outline.holds(2, 2.5) and outline.holds(0.5, 1.5)
    assert not outline.holds(2, 1.5)


@pytest.mark.parametrize("closed", [True, False])
def test_the_last_point_may_repeat_the_first(closed):
    ring = a_ring(12, 0.1)
    assert Outline.of([*ring, ring[0]] if closed else ring).holds(47.2, -1.5)


@pytest.mark.parametrize("points", [[], [(1, 2)], [(1, 2), (3, 4), (1, 2)], [("x", 2)] * 3])
def test_what_draws_nothing_is_refused(points):
    with pytest.raises(ValueError, match=r"outline|convert"):
        Outline.of(points)


# --- Times ------------------------------------------------------------------------------------


def test_the_shortest_time_that_is_enough():
    reach = a_reach(CENTRE)  # 0.01° a minute
    assert reach.minutes(47.2316, -1.5483) == 5
    assert reach.minutes(47.2316 + 0.051, -1.5483) == 10
    assert reach.minutes(47.2316 + 0.61, -1.5483) == 75
    assert reach.minutes(47.2316 + 1.79, -1.5483) == 180
    assert reach.minutes(47.2316 + 1.81, -1.5483) is None


@pytest.mark.parametrize(
    ("ride", "limit", "enough"),
    [
        (Ride(30), 30, True),
        (Ride(35), 30, False),
        (Ride(None), 180, False),
        # Within five minutes, more or less: the page of the listing doesn't say the street.
        (Ride(20, 5), 30, True),
        (Ride(25, 5), 30, True),
        (Ride(30, 5), 30, None),
        (Ride(35, 5), 30, None),
        (Ride(40, 5), 30, False),
        (Ride(None, 5), 180, None),
        (Ride(None, 5), 150, False),
        (Ride(5, 5), 5, None),
    ],
)
def test_a_doubt_is_neither_yes_nor_no(ride, limit, enough):
    assert ride.within(limit) is enough


def test_the_exact_place_of_a_home_has_no_margin(towns):
    known = Facts(latitude=47.23456, longitude=-1.54321, city="Nantes", postcode="44000")
    assert ride_of(known, towns, WORK, a_reach(CENTRE)) == Ride(5)


@pytest.mark.parametrize(
    "known",
    [
        Facts(latitude=47.23, longitude=-1.54, city="Nantes", postcode="44000"),  # blurred
        Facts(city="Nantes", postcode="44000"),  # its town alone
    ],
)
def test_an_unsure_place_has_a_margin(towns, known):
    assert ride_of(known, towns, WORK, a_reach(CENTRE)) == Ride(5, 5)
    on_foot = Trip("Travail", CENTRE, TravelMode.WALK, 30)
    assert ride_of(known, towns, on_foot, a_reach(CENTRE)) == Ride(5, 30)


@pytest.mark.parametrize("known", [Facts(), Facts(city="Trifouilly"), Facts(postcode="44440")])
def test_without_a_town_nothing_is_said(towns, known):
    assert ride_of(known, towns, WORK, a_reach(CENTRE)) is None


# --- What the IGN is asked ----------------------------------------------------------------------


def test_the_ign_never_sees_the_name_of_a_place():
    asked = questions(Trip("Chez mes parents", Place("12 rue inventée", 47.5, -1.25)))
    assert asked == {minutes: f"car 47.50000 -1.25000 {minutes}" for minutes in MINUTES}


def test_the_same_place_is_asked_about_once():
    """Whatever its name, its limit, and the searches that hold it."""
    again = Trip("Bureau", Place("Mon bureau", 47.2316, -1.5483), minutes=45)
    assert address_of(again) == address_of(WORK)
    assert address_of(again) != address_of(Trip("Travail", CENTRE, TravelMode.WALK))


def test_a_trip_is_measured_once_all_its_answers_are_there():
    """With one missing, 25 minutes would pass for 30."""
    outlines = {one: a_square(CENTRE, 0.01 * m) for m, one in questions(WORK).items()}
    known = reaches([WORK], outlines)
    assert known.keys() == {address_of(WORK)}
    assert isinstance(known[address_of(WORK)], Reach)
    del outlines[questions(WORK)[25]]
    assert reaches([WORK], outlines) == {}
