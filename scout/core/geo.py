"""The towns of France: names, postcodes, positions, distances. No network."""

import csv
import re
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from functools import cache
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

from scout.core.french import bare
from scout.core.listing import Facts

FILE = Path(__file__).with_name("communes.csv")

_SAINT = re.compile(r"\bst(e?)\b")
_DISTRICT = re.compile(r"(paris|lyon|marseille) 0?(\d{1,2}) ?(?:er|e|eme)?(?: arrondissement)?")


@dataclass(frozen=True, slots=True)
class Town:
    """A town, a district of Paris, Lyon or Marseille, or a former town."""

    insee: str
    name: str
    postcodes: tuple[str, ...]  # none for a former town: those of the town it joined
    latitude: float  # of the centre
    longitude: float
    population: int = 0  # 0 when unknown
    part_of: str | None = None  # the town that holds this district or former town


class Towns:
    def __init__(self, towns: Iterable[Town]) -> None:
        towns = list(towns)
        self.names = frozenset(town.name for town in towns)
        """As they are written on a map, former ones included."""
        # A town that changed its name has a second line: same code, former name.
        self._by_insee = {t.insee: t for t in towns if t.insee != t.part_of}
        self._parts: dict[str, list[Town]] = defaultdict(list)
        self._by_postcode: dict[str, list[Town]] = defaultdict(list)
        self._by_key: dict[str, list[Town]] = defaultdict(list)
        self._by_words: list[tuple[str, Town]] = []
        self._longer: dict[str, list[Town]] = {}
        self._nearest: dict[tuple[float, float], Town | None] = {}
        for town in self._by_insee.values():
            if town.part_of:
                self._parts[town.part_of].append(town)
            for postcode in town.postcodes:
                self._by_postcode[postcode].append(town)
        for line in towns:
            town = self._by_insee[line.insee]
            for name in {line.name, line.name.replace("œ", " ")}:  # some sites lose this letter
                self._by_key[_key(name)].append(town)
            self._by_words.append((f"{_words(line.name)} ", town))

    def get(self, insee: str) -> Town | None:
        return self._by_insee.get(insee)

    def named(self, name: str, code: str | None = None) -> tuple[Town, ...]:
        """Every town that this name and this code may mean. Empty when none is known.

        ``name`` as a person or a web address writes it: « ST-HERBLAIN », « l-hay-les-roses »,
        « Paris 20 ». Many towns share their name, and only the code tells them apart.
        ``code`` is a postcode, or the INSEE code that some sites use instead.
        """
        found = self._by_key.get(_key(name)) or self._starting_with(name)
        if not code:
            return tuple(self._widest(found))
        exact = [t for t in found if code in t.postcodes] or [
            t for t in found if code in (t.insee, t.part_of, *self._postcodes(t))
        ]
        if exact:
            parts = [part for town in exact for part in self._parts.get(town.insee, ())]
            districts = [part for part in parts if code in part.postcodes]
            return tuple(districts or self._widest(exact))
        around = self._by_postcode.get(code) or [t for t in [self.get(code)] if t]
        # The name and the code disagree, or one of them is misspelt: either may be right.
        near = [t for t in found if t.insee[:2] == code[:2]] if around else found
        return tuple({t.insee: t for t in [*self._narrowest(around), *near]}.values())

    def of(self, facts: Facts) -> tuple[Town, ...]:
        """Every town that a listing may be in, from what it says of its place."""
        town = self.get(facts.insee) if facts.insee else None
        if town:
            # The code of the whole city, and the postcode of one of its districts.
            parts = self._parts.get(town.insee, ())
            return tuple(p for p in parts if facts.postcode in p.postcodes) or (town,)
        return self.named(facts.city or "", facts.postcode)

    def covering(self, codes: Collection[str]) -> frozenset[str]:
        """These towns with their districts and former towns: what choosing them means."""
        return frozenset(codes).union(
            part.insee for code in codes for part in self._parts.get(code, ())
        )

    def reachable(self, codes: Collection[str]) -> frozenset[str]:
        """Every code that the address of a listing in these towns may lead to.

        A listing in « Paris 20e » may only say « Paris »: the whole town is added.
        """
        whole = {t.part_of for t in map(self.get, codes) if t and t.part_of}
        return self.covering(codes) | whole

    def within(self, latitude: float, longitude: float, kilometers: float) -> list[Town]:
        """Towns whose centre is at most this far."""
        height = kilometers / 111  # of the square that holds the circle, in degrees
        return [
            town
            for town in self._by_insee.values()
            if abs(town.latitude - latitude) <= height
            and distance(latitude, longitude, town.latitude, town.longitude) <= kilometers
        ]

    def nearest(self, latitude: float, longitude: float) -> Town | None:
        """The one whose centre is the closest. None when nothing is near, as at sea."""
        spot = latitude, longitude
        if spot not in self._nearest:  # asked again for each listing
            around = next(filter(None, (self.within(*spot, far) for far in (2, 10, 50))), [])
            self._nearest[spot] = min(
                around, key=lambda t: distance(*spot, t.latitude, t.longitude), default=None
            )
        return self._nearest[spot]

    def suggest(self, text: str, limit: int = 8) -> list[Town]:
        """What a person typing a name or a postcode may mean, the largest towns first."""
        start = _key(text)
        if not start:
            return []
        if start.isdigit():
            codes = {code for code in self._by_postcode if code.startswith(start)}
            found = [t for code in codes for t in self._by_postcode[code]]
        else:
            keys = [key for key in self._by_key if key.startswith(start)]
            found = [t for key in keys for t in self._by_key[key]]
        unique = {t.insee: t for t in found}.values()
        return sorted(unique, key=lambda t: (_key(t.name) != start, -t.population, t.name))[:limit]

    def _starting_with(self, name: str) -> list[Town]:
        """Towns that merged keep their short name in everyone's mouth: « Ancenis »."""
        start = f"{_words(name)} "
        if start == " ":
            return []
        if start not in self._longer:
            self._longer[start] = [t for words, t in self._by_words if words.startswith(start)]
        return self._longer[start]

    def _postcodes(self, town: Town) -> tuple[str, ...]:
        whole = self.get(town.part_of) if town.part_of else None
        return town.postcodes or (whole.postcodes if whole else ())

    def _widest(self, towns: Iterable[Town]) -> list[Town]:
        """Without the parts whose whole town is there too."""
        held = {town.insee: town for town in towns}
        return [town for town in held.values() if town.part_of not in held]

    def _narrowest(self, towns: Iterable[Town]) -> list[Town]:
        """Without the whole towns when a part of them is there too."""
        held = {town.insee: town for town in towns}
        wholes = {town.part_of for town in held.values()}
        return [town for town in held.values() if town.insee not in wholes]


@cache
def load_towns() -> Towns:
    """Read once, then shared: it takes a third of a second."""
    with FILE.open(encoding="utf-8", newline="") as file:
        rows = csv.reader((line for line in file if not line.startswith("#")), delimiter=";")
        next(rows)  # the names of the columns
        return Towns(
            Town(
                insee, name, tuple(codes.split()), float(lat), float(lon), int(size), whole or None
            )
            for insee, name, codes, lat, lon, size, whole in rows
        )


def distance(from_lat: float, from_lon: float, to_lat: float, to_lon: float) -> float:
    """As the crow flies, in kilometres."""
    a, b, c, d = map(radians, (from_lat, from_lon, to_lat, to_lon))
    half = sin((c - a) / 2) ** 2 + cos(a) * cos(c) * sin((d - b) / 2) ** 2
    return 2 * 6371 * asin(sqrt(half))


def _words(name: str) -> str:
    return _SAINT.sub(r"saint\1", bare(name))


def _key(name: str) -> str:
    """Sites drop hyphens, apostrophes and accents, each in its own way: only letters remain."""
    words = _words(name)
    district = _DISTRICT.fullmatch(words)
    if district:
        words = f"{district[1]} {int(district[2])}"
    return words.replace(" ", "")
