"""Where a search looks, and for what: the part of it that an address can answer.

The loop asks the sites for it, and the dashboard says when a home is out of it.
"""

from collections.abc import Collection
from dataclasses import dataclass
from functools import lru_cache

from scout.core.criteria import (
    Communes,
    Level,
    OneOf,
    Place,
    Search,
    TravelMode,
    TravelTime,
    Within,
)
from scout.core.geo import Town, Towns
from scout.core.listing import Facts, Kind

SPEED = {TravelMode.CAR: 130, TravelMode.WALK: 6}
"""Kilometres per hour, never exceeded: enough to bound a travel time until milestone 7."""


@dataclass(frozen=True, slots=True)
class Zone:
    """Where one search looks, and for what."""

    kinds: frozenset[Kind]
    towns: frozenset[str]  # INSEE codes

    def may_hold(self, kind: Kind | None, towns: Collection[str]) -> bool:
        return (kind is None or kind in self.kinds) and not self.towns.isdisjoint(towns)


@dataclass(frozen=True, slots=True)
class Scope:
    """One zone per search: houses wanted here and flats wanted there stay apart."""

    zones: tuple[Zone, ...] = ()

    def may_hold(self, kind: Kind | None, towns: Collection[str]) -> bool:
        """Whether a listing of this kind, in one of these towns, could suit a search.

        ``towns`` holds every town that the address may mean. A doubt counts as a
        yes: the page of the listing will settle it.
        """
        return any(zone.may_hold(kind, towns) for zone in self.zones)

    def concerns(self, known: Facts, towns: Towns) -> bool:
        """The same, for a home whose listings were read. They may name a place that Scout
        doesn't know: it is looked at all the same, and the user is told so."""
        codes = [town.insee for town in towns.of(known)]
        return not codes or self.may_hold(known.kind, codes)

    def covers(self, other: "Scope") -> bool:
        """Whether whoever looked for this has also looked everywhere ``other`` asks for."""
        return all(
            self.may_hold(kind, (town,))
            for zone in other.zones
            for kind in zone.kinds
            for town in zone.towns
        )


def zone_of(search: Search, towns: Towns) -> Zone:
    """The kinds and the towns that a search looks at. Outside, a listing doesn't concern it.

    Only required criteria draw it. « Villes » and « Rayon » add up: a town of the
    list, or a town whose centre is in the circle. The town that holds the centre of the
    circle always counts: from an address, a small circle may not reach any centre.
    « Temps de trajet » then removes what is too far to be reached in time, and
    « Communes exclues » what it names.
    """
    settings = {c.key: c.setting for c in search.criteria if c.level is Level.REQUIRED}
    kinds: frozenset[Kind] = frozenset()
    if isinstance(kind := settings.get("kind"), OneOf):
        kinds = frozenset(map(Kind, kind.values))

    named: set[str] | None = None
    if isinstance(cities := settings.get("cities"), Communes):
        named = set(towns.reachable([commune.insee for commune in cities.communes]))
    if isinstance(circle := settings.get("radius"), Within):
        named = (named or set()) | _around(towns, circle)
    if isinstance(trip := settings.get("travel_time"), TravelTime):
        reach = _around(towns, Within(trip.to, SPEED[trip.by] * trip.minutes / 60))
        named = reach if named is None else named & reach
    if isinstance(excluded := settings.get("excluded_cities"), Communes):
        named = (named or set()) - towns.covering([c.insee for c in excluded.communes])
    return Zone(kinds, frozenset(named or ()))


@lru_cache(maxsize=64)
def _around(towns: Towns, circle: Within) -> frozenset[str]:
    """Kept: every listing asks again where each search looks."""
    center = circle.center
    near = towns.within(center.latitude, center.longitude, circle.kilometers)
    # An address may only name the city that one of these districts belongs to.
    around = frozenset(town.insee for town in near) | {t.part_of for t in near if t.part_of}
    home = town_at(center, towns)
    return around | towns.reachable([home.insee]) if home else around


def town_at(place: Place, towns: Towns) -> Town | None:
    """The town that holds this point. Without its code, the one whose centre is the closest."""
    return towns.get(place.insee or "") or towns.nearest(place.latitude, place.longitude)
