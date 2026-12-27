"""How long it takes to come to a place that counts, from anywhere around it.

For one address, the IGN draws the outline of all the places from which one comes to it in so
many minutes. Scout asks for one outline for each of ``MINUTES``, once, and measures by itself
from then on: the IGN sees the address, and never the homes that are looked at.

Held against the routes of the IGN itself from 40 towns, 31 are within five minutes, and the 9
others well beyond an hour. Neither traffic jams nor public transport.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from math import floor

from scout.core.criteria import MINUTES, TravelMode, Trip
from scout.core.geo import Towns, blurred
from scout.core.listing import Facts

_ROWS = 100  # in a degree of latitude: a kilometre each, or so
_MARGIN = {TravelMode.CAR: 5, TravelMode.WALK: 30}
"""Minutes more or less, from a home of which only the town is known, or the square
kilometre: the centre of its town may be three kilometres away."""

BY = {TravelMode.CAR: "en voiture", TravelMode.WALK: "à pied"}

_Side = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True, eq=False)
class Outline:
    """A closed line, around all the places from which one comes in time.

    ``points`` are longitude then latitude, as in GeoJSON. The longest have thousands of them,
    and thousands of homes are held against each: the sides are looked up by latitude.
    """

    points: tuple[tuple[float, float], ...]
    _sides: Mapping[int, Sequence[_Side]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        sides: dict[int, list[_Side]] = defaultdict(list)
        for (x1, y1), (x2, y2) in pairwise((*self.points, *self.points[:1])):
            for row in range(_row(min(y1, y2)), _row(max(y1, y2)) + 1):
                sides[row].append((x1, y1, x2, y2))
        object.__setattr__(self, "_sides", dict(sides))

    @classmethod
    def of(cls, points: Iterable[Sequence[float]]) -> "Outline":
        """From GeoJSON. ``ValueError`` when it draws nothing."""
        found = tuple((float(x), float(y)) for x, y in points)
        if len(set(found)) < 3:
            raise ValueError("three points at least make an outline")
        return cls(found)

    def holds(self, latitude: float, longitude: float) -> bool:
        """Whether this place is inside: a line from there to the east cuts it an odd number of
        times."""
        inside = False
        for x1, y1, x2, y2 in self._sides.get(_row(latitude), ()):
            crosses = (y1 > latitude) is not (y2 > latitude)
            if crosses and longitude < (x2 - x1) * (latitude - y1) / (y2 - y1) + x1:
                inside = not inside
        return inside


@dataclass(frozen=True, slots=True)
class Reach:
    """From where one comes to an address, and in how long."""

    outlines: Mapping[int, Outline]  # one for each of ``MINUTES``

    def minutes(self, latitude: float, longitude: float) -> int | None:
        """The shortest time that is enough. None: none of ``MINUTES`` is."""
        within = (one for one in MINUTES if self.outlines[one].holds(latitude, longitude))
        return next(within, None)


@dataclass(frozen=True, slots=True)
class Ride:
    """The way from one home to an address."""

    minutes: int | None  # the shortest of ``MINUTES`` that is enough. None: not one of them is
    margin: int = 0  # minutes more or less, when nobody says where the home is exactly

    def within(self, limit: int) -> bool | None:
        """Whether ``limit``, one of ``MINUTES``, is enough. None: too close to tell."""
        if self.minutes is not None and self.minutes + self.margin <= limit:
            return True
        above = len(MINUTES) if self.minutes is None else MINUTES.index(self.minutes)
        least = MINUTES[above - 1] if above else 0
        return False if least - self.margin >= limit else None


def furthest(limit: int, by: TravelMode) -> int:
    """The longest of ``MINUTES`` at which the centre of a town may be, when a home in it can
    still be within ``limit``: beyond, ``Ride.within`` rules it out."""
    steps = pairwise((0, *MINUTES))
    return max(minutes for before, minutes in steps if before < limit + _MARGIN[by])


def ride_of(facts: Facts, towns: Towns, trip: Trip, reach: Reach) -> Ride | None:
    """How long this trip takes from this home. None when its town isn't sure."""
    if facts.latitude is not None and facts.longitude is not None:
        spot = facts.latitude, facts.longitude
        return Ride(reach.minutes(*spot), _MARGIN[trip.by] if blurred(*spot) == spot else 0)
    match towns.of(facts):
        case (town,):
            return Ride(reach.minutes(town.latitude, town.longitude), _MARGIN[trip.by])
    return None


def address_of(trip: Trip) -> str:
    """The same for two trips that go to the same place in the same way, whatever their names."""
    return f"{trip.by} {trip.to.latitude:.5f} {trip.to.longitude:.5f}"


def questions(trip: Trip) -> dict[int, str]:
    """What the IGN is to be asked for this trip, by minutes. Each has an answer of its own."""
    return {minutes: f"{address_of(trip)} {minutes}" for minutes in MINUTES}


def reaches(trips: Iterable[Trip], outlines: Mapping[str, Outline]) -> dict[str, Reach]:
    """By ``address_of``. Only for the trips whose ``questions`` all have their answer: with one
    missing, Scout would say 30 minutes for a home that is at 25."""
    asked = {address_of(trip): questions(trip) for trip in trips}
    return {
        address: Reach({minutes: outlines[one] for minutes, one in all_of_them.items()})
        for address, all_of_them in asked.items()
        if outlines.keys() >= set(all_of_them.values())
    }


def _row(latitude: float) -> int:
    return floor(latitude * _ROWS)
