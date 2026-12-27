"""What homes of the same kind and about the same size were sold for, in the same town.

From the sales that the State publishes twice a year, « DVF ». Pure: the loop judges with it,
and the dashboard shows it.

Measured on the 46,586 sales of a single home in one département, from January 2024 to June
2026: 94 homes in 100 have enough to be compared with, and half of the later sales fell within
16 % of what this says. The sales next door, or the size of the land, hardly do better.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from statistics import quantiles
from typing import Any

from scout.core.french import percent
from scout.core.geo import CITIES, Town, Towns
from scout.core.listing import Facts, Kind, Newness, SaleForm

ENOUGH = 10
"""Fewer sales than this, and a single odd price would move the middle one too much."""

_ALIKE = (0.25, 0.5)
"""How much smaller or larger the homes sold may be. The closest first, the others if needed."""

_NOT_PUBLISHED = ("57", "67", "68", "976")
"""Where the land register is not kept by the tax office: no sale is published."""


@dataclass(frozen=True, slots=True)
class Sales:
    """Those of one town, of a single home each. Neither an address nor a position."""

    since: date
    until: date
    homes: Mapping[Kind, tuple[tuple[int, int], ...]]  # price in euros, living area in m²

    def to_plain(self) -> dict[str, Any]:
        return {
            "since": self.since.isoformat(),
            "until": self.until.isoformat(),
            "homes": {kind.value: list(map(list, them)) for kind, them in self.homes.items()},
        }

    @classmethod
    def from_plain(cls, data: Mapping[str, Any]) -> "Sales":
        """The inverse. ``ValueError`` for anything else."""
        try:
            return cls(
                since=date.fromisoformat(data["since"]),
                until=date.fromisoformat(data["until"]),
                homes={
                    Kind(kind): tuple((int(price), int(area)) for price, area in them)
                    for kind, them in data["homes"].items()
                },
            )
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"these are no sales: {error!r}") from error


@dataclass(frozen=True, slots=True)
class Market:
    """One home held against them. Prices are in euros per m²."""

    asked: float
    usual: float  # half of the sales are below
    low: float  # a quarter are
    high: float  # three quarters are
    count: int
    smallest: int  # living areas of the homes sold, in m²
    largest: int
    since: date
    until: date

    @property
    def gap(self) -> float:
        """0.08: it asks for 8 % more than the usual price."""
        return self.asked / self.usual - 1


@dataclass(frozen=True, slots=True)
class NoMarket:
    """Why there is nothing to compare a home with. French, one sentence, for the user."""

    reason: str
    lasting: bool = True  # False: more may come from the public service


def beside_the_sales(share: float) -> str:
    """« 8 % de plus que les ventes récentes », for 8."""
    if not share:
        return "au prix des ventes récentes"
    more = "plus" if share > 0 else "moins"
    return f"{percent(abs(share))} de {more} que les ventes récentes"


def towns_to_ask(facts: Facts, towns: Towns) -> frozenset[str]:
    """INSEE codes of the sales that would tell of this home. Empty: they could not."""
    if incomparable(facts) is not None:
        return frozenset()
    found = towns.of(facts)
    if len(found) != 1 or _is_silent(found[0]):
        return frozenset()
    return _codes(found[0], towns)


def market_of(facts: Facts, towns: Towns, known: Mapping[str, Sales]) -> Market | NoMarket:
    """``known``: by INSEE code, what the public service gave of each town that it was asked for."""
    if (reason := incomparable(facts)) is not None:
        return NoMarket(reason)
    match towns.of(facts):
        case ():
            return NoMarket("Commune non précisée.")
        case (town,):
            pass
        case _:
            return NoMarket("L'annonce ne dit pas sûrement dans quelle commune est ce bien.")
    if _is_silent(town):
        return NoMarket("L'État ne publie pas les ventes en Alsace, en Moselle ni à Mayotte.")
    codes = _codes(town, towns)
    if not codes <= known.keys():
        return NoMarket("Scout n'a pas encore demandé les ventes de cette commune.", lasting=False)
    price, area = facts.price or 0, facts.living_area or 0  # told: see ``incomparable``
    here = [known[code] for code in codes]
    sold = [sale for one in here for sale in one.homes.get(facts.kind or Kind.OTHER, ())]
    for share in _ALIKE:
        alike = [(paid, size) for paid, size in sold if abs(size / area - 1) <= share]
        if len(alike) >= ENOUGH:
            break
    else:
        return NoMarket("Trop peu de biens semblables vendus dans la commune en deux ans.")
    low, usual, high = quantiles([paid / size for paid, size in alike], method="inclusive")
    sizes = [size for _, size in alike]
    return Market(
        asked=price / area,
        usual=usual,
        low=low,
        high=high,
        count=len(alike),
        smallest=min(sizes),
        largest=max(sizes),
        since=min(one.since for one in here),
        until=max(one.until for one in here),
    )


def incomparable(facts: Facts) -> str | None:
    """What keeps this home from any comparison, wherever it is. None: nothing does."""
    if facts.kind not in (Kind.HOUSE, Kind.APARTMENT):
        return "Scout ne compare que les maisons et les appartements."
    if facts.price is None:
        return "Prix non précisé."
    if not facts.living_area:
        return "Surface habitable non précisée."
    if facts.newness is Newness.NEW:
        return "Un logement neuf se vend plus cher que les anciens : rien à quoi le comparer."
    if facts.sale_forms and not facts.sale_forms <= _ORDINARY:
        return "Le prix d'une vente particulière ne se compare pas aux autres."
    return None


_ORDINARY: Collection[SaleForm] = frozenset({SaleForm.TENANTED})
"""A tenant lowers the price a little, a life annuity changes its meaning."""


def _is_silent(town: Town) -> bool:
    return town.insee.startswith(_NOT_PUBLISHED)


def _codes(town: Town, towns: Towns) -> frozenset[str]:
    """Those that its sales are published under: of the town that holds it today, or of each
    district of a city that has some."""
    town = towns.today(town)
    if town.insee not in CITIES:
        return frozenset({town.insee})
    parts = map(towns.get, towns.covering([town.insee]) - {town.insee})
    return frozenset(one.insee for one in parts if one and one.part_of == town.insee)
