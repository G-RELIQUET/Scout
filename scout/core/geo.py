"""The towns of France: names, postcodes, positions, distances. No network."""

import csv
import re
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from functools import cache
from itertools import takewhile
from math import asin, cos, radians, sin, sqrt
from operator import itemgetter
from pathlib import Path

from scout.core.french import bare
from scout.core.listing import Facts

FILE = Path(__file__).with_name("communes.csv")

_SAINT = re.compile(r"\bst(e?s?)\b")
_ARTICLE = re.compile(r"(?:les?|la|l) ")
_SPOTS = 100_000  # positions remembered. A site may send as many as it likes
_FARTHEST = 8  # kilometres from the centre of a town, or of one of its parts, to a home
_DRIFT = 5  # kilometres between two blurred positions of one home. The most ever seen: 4
CITIES = ("13055", "69123", "75056")
"""Marseille, Lyon and Paris: public services know them by district."""

_DISTRICT = re.compile(r"(paris|lyon|marseille) 0?(\d{1,2}) ?(?:er|e|eme)?(?: arrondissement)?")


@dataclass(frozen=True, slots=True)
class Town:
    """A town, a district of Paris, Lyon or Marseille, a former town, or a place in one of these
    that has its own name in addresses: « Le Cap-d'Agde »."""

    insee: str  # « 34003-le-cap-d-agde » for a place: it has no code of its own
    name: str
    postcodes: tuple[str, ...]  # none for a former town or a place: those of what holds it
    latitude: float  # of the centre. For a place, of what holds it
    longitude: float
    population: int = 0  # 0 when unknown
    part_of: str | None = None  # the town that holds it, or the district for a place in a city

    @property
    def is_place(self) -> bool:
        """Whether it has only ever been a part of a town, with a name of its own."""
        return "-" in self.insee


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
        # Only for a name that no town has: a place, or a town without its article, « Gosier ».
        self._by_other_name: dict[str, list[Town]] = defaultdict(list)
        self._by_words: list[tuple[str, Town]] = []
        self._nearest: dict[tuple[float, float], Town | None] = {}
        self._around: dict[tuple[str, float], frozenset[str]] = {}
        for town in self._by_insee.values():
            if town.part_of:
                self._parts[town.part_of].append(town)
            for postcode in town.postcodes:
                self._by_postcode[postcode].append(town)
        for line in towns:
            town, words = self._by_insee[line.insee], _words(line.name)
            names = self._by_other_name if line.is_place else self._by_key
            for name in {line.name, line.name.replace("œ", " ")}:  # some sites lose this letter
                names[name_key(name)].append(town)
            if _ARTICLE.match(words):
                self._by_other_name[name_key(_ARTICLE.sub("", words, count=1))].append(town)
            if not line.is_place:
                self._by_words.append((f"{words} ", town))
        self._by_words.sort(key=itemgetter(0))

    def get(self, insee: str) -> Town | None:
        return self._by_insee.get(insee)

    def today(self, town: Town) -> Town:
        """The town that a former one, or a place, is a part of today. Public services know no
        other. A district of Paris, Lyon or Marseille stays one."""
        while town.part_of and town.part_of not in CITIES and (whole := self.get(town.part_of)):
            town = whole
        return town

    def named(self, name: str, code: str | None = None) -> tuple[Town, ...]:
        """Every town that this name and this code may mean. Empty when none is known.

        ``name`` as a person or a web address writes it: « ST-HERBLAIN », « l-hay-les-roses »,
        « Paris 20 ». Many towns share their name, and only the code tells them apart.
        ``code`` is a postcode, or the INSEE code that some sites use instead.
        """
        key = name_key(name)
        found = self._by_key.get(key) or [
            *self._by_other_name.get(key, ()),
            *self._starting_with(name),
        ]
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

    def agree(self, facts: Facts) -> bool:
        """Whether the position of a listing may be in its own town.

        Some sites put a home at sea, or where its agency is. A handful of towns are wider than
        ``_FARTHEST``, like Arles: a home far from its centre is then placed by its town alone.
        Without a town that Scout knows, nothing denies the position.
        """
        ours = map(self.get, self.covering([town.insee for town in self.of(facts)]))
        far = [
            distance(facts.latitude, facts.longitude, town.latitude, town.longitude) > _FARTHEST
            for town in filter(None, ours)
        ]
        return not far or not all(far)

    def covering(self, codes: Collection[str]) -> frozenset[str]:
        """These towns with all that they hold: what choosing them means."""
        parts = {part.insee for code in codes for part in self._parts.get(code, ())}
        return frozenset(codes) | (self.covering(parts) if parts else parts)

    def reachable(self, codes: Collection[str]) -> frozenset[str]:
        """Every code that the address of a listing in these towns may lead to.

        A listing in « Paris 20e » may only say « Paris »: the whole town is added.
        """
        found, wholes = self.covering(codes), codes
        while wholes := {t.part_of for t in map(self.get, wholes) if t and t.part_of}:
            found |= wholes
        return found

    def within(self, latitude: float, longitude: float, kilometers: float) -> list[Town]:
        """Towns whose centre is at most this far."""
        height = kilometers / 111  # of the square that holds the circle, in degrees
        return [
            town
            for town in self._by_insee.values()
            if abs(town.latitude - latitude) <= height
            and distance(latitude, longitude, town.latitude, town.longitude) <= kilometers
        ]

    def around(self, codes: Collection[str], kilometers: float) -> frozenset[str]:
        """These towns, and those whose centre is at most this far from theirs."""
        for town in filter(None, map(self.get, codes)):
            if (town.insee, kilometers) not in self._around:  # asked again for each listing
                near = self.within(town.latitude, town.longitude, kilometers)
                self._around[town.insee, kilometers] = frozenset(one.insee for one in near)
        return frozenset().union(*(self._around.get((code, kilometers), ()) for code in codes))

    def nearest(self, latitude: float, longitude: float) -> Town | None:
        """The one whose centre is the closest. None when nothing is near, as at sea."""
        spot = latitude, longitude
        if spot not in self._nearest:  # asked again for each listing
            if len(self._nearest) >= _SPOTS:
                self._nearest.clear()
            around = next(filter(None, (self.within(*spot, far) for far in (2, 10, 50))), [])
            self._nearest[spot] = min(
                around,  # a place is put where its town is: the town comes first
                key=lambda t: (distance(*spot, t.latitude, t.longitude), t.is_place),
                default=None,
            )
        return self._nearest[spot]

    def suggest(self, text: str, limit: int = 8) -> list[Town]:
        """What a person typing a name or a postcode may mean, the largest towns first."""
        start = name_key(text)
        if not start:
            return []
        if start.isdigit():
            codes = {code for code in self._by_postcode if code.startswith(start)}
            found = [t for code in codes for t in self._by_postcode[code]]
        else:
            names = (self._by_key, self._by_other_name)
            found = [
                t for held in names for key in held if key.startswith(start) for t in held[key]
            ]
        unique = {t.insee: t for t in found}.values()
        return sorted(unique, key=lambda t: (name_key(t.name) != start, -t.population, t.name))[
            :limit
        ]

    def _starting_with(self, name: str) -> list[Town]:
        """Towns that merged keep their short name in everyone's mouth: « Ancenis »."""
        start = f"{_words(name)} "
        if start == " ":
            return []
        first = bisect_left(self._by_words, start, key=itemgetter(0))
        after = (self._by_words[at] for at in range(first, len(self._by_words)))
        return [town for _, town in takewhile(lambda one: one[0].startswith(start), after)]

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


def blurred(latitude: float, longitude: float) -> tuple[float, float]:
    """A position that its site hides on purpose: two decimals, about a kilometre, to say so."""
    return round(latitude, 2), round(longitude, 2)


def is_same_blur(one: tuple[float, float], other: tuple[float, float]) -> bool:
    """Whether both may hide one home: such a site draws another position at each visit."""
    return blurred(*one) == one and blurred(*other) == other and distance(*one, *other) <= _DRIFT


def _words(name: str) -> str:
    return _SAINT.sub(r"saint\1", bare(name))


def name_key(name: str) -> str:
    """Sites drop hyphens, apostrophes and accents, each in its own way: only letters remain."""
    words = _words(name)
    district = _DISTRICT.fullmatch(words)
    if district:
        words = f"{district[1]} {int(district[2])}"
    return words.replace(" ", "")
