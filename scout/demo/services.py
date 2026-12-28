"""The public services of ``scout demo``: the real questions, and answers made up on the spot.

The same question always gets the same answer. None of them leaves the computer: not even the
address that someone types to try the form.
"""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import date, timedelta
from math import cos, pi, radians, sin
from random import Random

from scout.core.codec import to_plain
from scout.core.criteria import TravelMode, Trip
from scout.core.geo import Town, Towns
from scout.core.listing import Facts, Kind, Risk
from scout.core.market import Sales, towns_to_ask
from scout.core.public import Said, Service
from scout.core.risks import Danger, Dangers, place_of
from scout.core.state import SourceInfo
from scout.core.travel import questions
from scout.demo.homes import usual_price
from scout.search.enrich.base import Open

_DEGREE = 111.2  # kilometres, along a meridian


class _Invented:
    """What the three have in common: one line in the journal, and an answer to everything."""

    service: Service
    label: str
    lasts = timedelta(days=365)

    def __init__(self) -> None:
        home = f"https://{self.service}.example"
        self.sites = (SourceInfo(key=self.service, label=self.label, home=home, kinds=frozenset()),)

    def together(self, about: Sequence[str], towns: Towns) -> Iterable[Sequence[str]]:
        return [about] if about else []

    async def answer(self, about: Sequence[str], site: Open, towns: Towns) -> Mapping[str, Said]:
        (info,) = self.sites
        await site(info).page(f"{info.home}/reponses")
        return {one: self._say(one, towns) for one in about}

    def _say(self, question: str, towns: Towns) -> Said:
        raise NotImplementedError


class InventedTrips(_Invented):
    service = Service.TRIPS
    label = "Trajets inventés"

    def questions(
        self, homes: Iterable[Facts], trips: Iterable[Trip], towns: Towns
    ) -> Iterable[str]:
        return (one for trip in trips for one in questions(trip).values())

    def _say(self, question: str, towns: Towns) -> Said:
        """Farther along a few main roads. The outline of 30 minutes holds that of 25."""
        address, _, minutes = question.rpartition(" ")
        by, latitude, longitude = address.split()
        dice, center = _dice(address), (float(latitude), float(longitude))
        turns = [dice.uniform(0, 2 * pi) for _ in range(3)]
        reach = _kilometers(TravelMode(by), int(minutes)) / _DEGREE
        outline = []
        for step in range(90):
            angle = 2 * pi * step / 90
            waves = zip((0.18, 0.13, 0.07), (2, 5, 11), turns, strict=True)
            far = reach * (1 + sum(size * sin(n * angle + turn) for size, n, turn in waves))
            east = far * sin(angle) / cos(radians(center[0]))
            outline.append([round(center[1] + east, 4), round(center[0] + far * cos(angle), 4)])
        return Said(answer=[*outline, outline[0]])


class InventedSales(_Invented):
    service = Service.SALES
    label = "Ventes inventées"
    _SINCE, _UNTIL = date(2024, 7, 1), date(2026, 6, 30)

    def questions(
        self, homes: Iterable[Facts], trips: Iterable[Trip], towns: Towns
    ) -> Iterable[str]:
        return (code for home in homes for code in sorted(towns_to_ask(home, towns)))

    def _say(self, question: str, towns: Towns) -> Said:
        town = towns.get(question)
        homes = {
            kind: tuple(_sold(town, kind) if town else ()) for kind in (Kind.HOUSE, Kind.APARTMENT)
        }
        sales = Sales(self._SINCE, self._UNTIL, homes)
        return Said(answer=sales.to_plain(), dated=self._UNTIL)


class InventedRisks(_Invented):
    service = Service.RISKS
    label = "Risques inventés"

    def questions(
        self, homes: Iterable[Facts], trips: Iterable[Trip], towns: Towns
    ) -> Iterable[str]:
        return (place for home in homes if (place := place_of(home, towns)) is not None)

    def _say(self, question: str, towns: Towns) -> Said:
        dice, whole_town = _dice(question), " " not in question
        flooded, polluted = dice.random() < 0.2, dice.random() < 0.1
        clay = dice.choice(("faible", "modéré", "important"))
        report = Dangers(
            asked={
                Risk.FLOOD: Danger("inondation", "risque connu ici" if flooded else "", flooded),
                Risk.CLAY: Danger("sols argileux", f"risque {clay}", clay != "faible"),
                Risk.POLLUTION: Danger(
                    "pollution des sols",
                    "au moins un site recensé aux alentours" if polluted else "",
                    None if polluted else False,
                ),
            },
            others=(Danger("radon", "risque important", True),) if dice.random() < 0.4 else (),
            whole_town=whole_town,
        )
        return Said(answer=to_plain(report))


SERVICES = (InventedTrips(), InventedSales(), InventedRisks())


def _dice(about: str) -> Random:
    return Random(about)  # noqa: S311, nothing secret


def _kilometers(by: TravelMode, minutes: int) -> float:
    """As the crow flies: a car starts in the streets of a town, then finds a fast road."""
    if by is TravelMode.WALK:
        return 0.06 * minutes
    return minutes * (0.4 + 0.6 * min(minutes, 60) / 60)


def _sold(town: Town, kind: Kind) -> Iterator[tuple[int, int]]:
    """More of them in a large town, around the price that the invented homes ask for."""
    dice = _dice(f"{town.insee} {kind} sales")
    small, large = (60, 190) if kind is Kind.HOUSE else (25, 110)
    for _ in range(min(12 + town.population // 400, 300)):
        area = dice.randint(small, large)
        yield round(area * usual_price(town) * dice.triangular(0.65, 1.3, 0.95)), area
