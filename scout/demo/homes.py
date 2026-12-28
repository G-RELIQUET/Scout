"""The homes of ``scout demo``, and what the agencies that sell them say of each one."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cached_property
from math import log10
from random import Random
from typing import Any

from scout.core.french import euros, number
from scout.core.geo import Town
from scout.core.listing import (
    Condition,
    Heating,
    Kind,
    Orientation,
    OutdoorSpace,
    StorageRoom,
    Transaction,
)
from scout.demo.photos import addresses

_CONDITIONS = {
    Condition.RENOVATED: (
        "L'intérieur a été refait récemment, avec soin.",
        "Tout a été refait récemment : cuisine, salle de bains et peintures.",
    ),
    Condition.GOOD: (
        "L'ensemble est bien entretenu : vous pouvez poser vos meubles.",
        "Un intérieur bien entretenu, prêt à habiter.",
    ),
    Condition.TO_REFRESH: (
        "Prévoyez un rafraîchissement des peintures et des sols.",
        "La décoration date : un rafraîchissement lui fera du bien.",
    ),
    Condition.MAJOR_WORKS: (
        "De gros travaux sont à prévoir, toiture et électricité.",
        "Tout est à repenser : de gros travaux attendent son prochain propriétaire.",
    ),
}


AGAIN = 10_000
"""Added to the number of a home that its agency puts back on sale: another listing, same home."""


def usual_price(town: Town) -> float:
    """Euros per m². Dearer in a large town."""
    return 1_900 + 900 * log10(1 + town.population / 5_000)


@dataclass(frozen=True)
class Invented:
    """One listing. The home follows from its kind, its town and its number, whoever sells it.

    What each agency decides follows from its key too: its fees, the day it publishes, its words
    and what it forgets to say.
    """

    kind: Kind
    town: Town
    index: int
    opening: datetime  # of the demonstration
    seller: str = ""

    @property
    def external_id(self) -> str:
        return f"{self.town.insee}-{self.kind}-{self.index}"

    @property
    def _home(self) -> str:
        return f"{self.town.insee}-{self.kind}-{self.index % AGAIN}"

    @property
    def is_back(self) -> bool:
        """The same agency had taken the home down, under another number."""
        return self.index >= AGAIN

    @cached_property
    def _is_reworded(self) -> bool:
        """Back with another text that says little: only the user can tell that it is the same."""
        return self.is_back and self._dice("in short").random() < 0.5

    def _dice(self, use: str) -> Random:
        """One per use, so that changing a sentence does not change the prices."""
        return Random(f"{self._home} {use}")  # noqa: S311, nothing secret

    def _own_dice(self, use: str) -> Random:
        """The same, for what another agency would do in its own way."""
        return self._dice(f"{self.seller} {use}{' again' * self._is_reworded}")

    # Its life on the site.

    @cached_property
    def published_at(self) -> datetime:
        """Two out of three were there before. The others are of the day, and half of those arrive
        in the first twenty minutes, early rather than late: the user sees Scout find them.
        """
        dice = self._own_dice("life")
        if self.is_back:
            return self.opening - timedelta(hours=dice.uniform(1, 25))
        if self.index % 3 < 2:
            return self.opening - timedelta(days=dice.uniform(5.5, 60))
        if dice.random() < 1 / 2:
            return self.opening + timedelta(minutes=1 + 19 * dice.random() ** 2)
        return self.opening - timedelta(minutes=dice.triangular(0, 25 * 60, 60))

    @cached_property
    def withdrawn_at(self) -> datetime | None:
        dice = self._own_dice("end")
        if self.is_back:
            return None
        if self.comes_back:
            return self.opening - timedelta(hours=dice.uniform(30, 90))
        gone = self.index % 3 == 1 and dice.random() < 0.15
        return self.opening - timedelta(hours=dice.uniform(1, 25)) if gone else None

    @cached_property
    def comes_back(self) -> bool:
        """Its agency takes it down, then puts it back for less, under another number."""
        return self.index % 3 == 0 and not self.is_back and self._own_dice("again").random() < 0.35

    def is_online(self, now: datetime) -> bool:
        return self.published_at <= now and not (self.withdrawn_at and self.withdrawn_at <= now)

    def price(self, now: datetime) -> int:
        """One in three gets cheaper on the day before the demonstration, at each agency in turn."""
        dice, own = self._dice("price"), self._own_dice("price")
        drop = dice.uniform(0.02, 0.06) if dice.random() < 0.33 else 0.0
        dropped = now >= self.opening - timedelta(hours=own.uniform(1, 20))
        if self.is_back:
            drop, dropped = self._dice("again").uniform(0.03, 0.09), True
        price = self._value * (1 - drop if dropped else 1) * own.choice((1, 1, 1.01, 1.02))
        return round(price / 500) * 500

    # What it says.

    @cached_property
    def _value(self) -> float:
        per_m2 = usual_price(self.town) * self._dice("value").triangular(0.75, 1.3, 1)
        truth = self._all
        if self.kind is Kind.LAND:
            return 25_000 + truth["land_area"] * per_m2 / 28
        if self.kind is Kind.BUILDING:
            return truth["living_area"] * per_m2 * 0.75
        works = truth["condition"] in (Condition.TO_REFRESH, Condition.MAJOR_WORKS)
        value = truth["living_area"] * per_m2 + truth.get("land_area", 0) * 25
        return value * (0.88 if works else 1)

    @cached_property
    def _all(self) -> dict[str, Any]:
        """The whole truth. The listing itself leaves some of it out."""
        dice = self._dice("facts")
        if self.kind is Kind.LAND:
            return {"land_area": dice.randrange(320, 2_400, 5)}
        year = dice.choice((1880, 1925, 1936, 1958, 1967, 1974, 1982, 1996, 2004, 2012, 2019))
        energy = min(max((2026 - year) // 18 + dice.randint(-1, 1), 0), 6)
        truth = {
            "year_built": year,
            "condition": dice.choice(tuple(Condition)),
            "energy_class": "ABCDEFG"[energy],
            "heating": {dice.choice((Heating.GAS, Heating.HEAT_PUMP, Heating.ELECTRIC))},
            "orientations": {dice.choice(tuple(Orientation))},
        }
        if self.kind is Kind.BUILDING:
            return truth | {"living_area": dice.randrange(160, 520, 5)}
        house = self.kind is Kind.HOUSE
        area = dice.randrange(68, 176) if house else dice.randrange(27, 104)
        rooms = max(round(area / 22), 1)
        truth |= {
            "living_area": area,
            "rooms": rooms,
            "bedrooms": max(rooms - (2 if house else 1), 0),
            "bathrooms": 1 + (area > 115),
            "parking_spaces": dice.choice((0, 1, 1, 2)),
            "storage_rooms": {StorageRoom.CELLAR} if dice.random() < 0.4 else set(),
        }
        if house:
            truth["pool"] = dice.random() < 0.12
            if dice.random() < 0.2:
                return truth | {"garden": False}
            return truth | {"garden": True, "land_area": dice.randrange(180, 1_200)}
        floor = dice.randint(0, 6)
        outside = dice.choice((OutdoorSpace.BALCONY, OutdoorSpace.TERRACE, None))
        return truth | {
            "floor": floor,
            "lift": floor > 3 or dice.random() < 0.4,
            "outdoor_spaces": {outside} if outside else set(),
            "condo_fees": dice.randrange(600, 3_200, 50),
        }

    def fields(self, now: datetime) -> dict[str, Any]:
        """What the page states, by name of ``Facts``. Real listings are never complete either."""
        dice = self._own_dice("omissions")
        always = ("living_area", "land_area", "rooms")
        often = 0.4 if self._is_reworded else 0.82
        stated = {k: v for k, v in self._all.items() if k in always or dice.random() < often}
        return (
            self._position
            | stated
            | {
                "transaction": Transaction.SALE,
                "kind": self.kind,
                "city": self.town.name,
                "postcode": self.town.postcodes[0],
                "price": self.price(now),
            }
        )

    @property
    def _position(self) -> dict[str, float]:
        """One agency tells the street, another blurs it, and a third only names the town."""
        where = self._dice("position")
        found = {
            "latitude": self.town.latitude + where.uniform(-0.012, 0.012),
            "longitude": self.town.longitude + where.uniform(-0.016, 0.016),
        }
        digits = self._own_dice("position").choice((4, 4, 2, None))
        return {} if digits is None else {name: round(at, digits) for name, at in found.items()}

    @property
    def photos(self) -> tuple[str, ...]:
        truth = self._all
        year, garden, pool = (truth.get(name, 0) for name in ("year_built", "garden", "pool"))
        return addresses(self.kind, year, garden=garden, pool=pool, name=self._home)

    @property
    def title(self) -> str:
        truth = self._all
        if self.kind is Kind.LAND:
            return f"Terrain à bâtir de {number(truth['land_area'])} m²"
        if self.kind is Kind.BUILDING:
            return "Immeuble de rapport en centre-ville"
        rooms = truth["rooms"]
        if self.kind is Kind.APARTMENT:
            name = "Studio" if rooms == 1 else f"Appartement {rooms} pièces"
            spaces = {OutdoorSpace.BALCONY: " avec balcon", OutdoorSpace.TERRACE: " avec terrasse"}
            return name + "".join(spaces[space] for space in truth["outdoor_spaces"])
        styles = {1880: "Longère", 1925: "Maison de bourg", 1936: "Maison des années 30"}
        style = styles.get(truth["year_built"], "Maison")
        return f"{style} {rooms} pièces{' avec jardin' if truth['garden'] else ''}"

    @property
    def description(self) -> str:
        sentences = self._sentences(self._own_dice("words"))
        return "\n\n".join([*sentences, "Annonce inventée pour la démonstration de Scout."])

    def _sentences(self, dice: Random) -> Iterator[str]:
        truth, name = self._all, self.town.name
        if self.kind is Kind.LAND:
            yield f"À {name}, terrain plat de {number(truth['land_area'])} m², à l'écart du bruit."
            yield dice.choice(("Viabilisé, prêt à construire.", "Réseaux en bordure du terrain."))
            return
        size = f"{truth['living_area']} m²"
        if self.kind is Kind.BUILDING:
            yield f"À {name}, immeuble de {size} divisé en plusieurs logements."
            yield "Un local en rez-de-chaussée, des caves et une cour commune."
            return
        rooms = f"{truth['rooms']} pièce{'s' if truth['rooms'] > 1 else ''}"
        where = dice.choice(("dans une rue calme", "près du centre", "à deux pas des commerces"))
        this = "cette maison" if self.kind is Kind.HOUSE else "cet appartement"
        yield dice.choice(
            (
                f"À {name}, {where}, {this} de {size} compte {rooms}.",
                f"{this.capitalize()} de {rooms} vous attend {where}, à {name} : {size}.",
            )
        )
        if self._is_reworded:
            yield "Contactez l'agence pour en savoir plus."
            return
        yield dice.choice(_CONDITIONS[truth["condition"]])
        if truth.get("garden"):
            land = f"{number(truth['land_area'])} m²"
            yield dice.choice(
                (
                    f"Le séjour s'ouvre sur un jardin clos, sur une parcelle de {land}.",
                    f"Le terrain de {land} laisse la place à un potager et à des jeux.",
                )
            )
        if self.kind is Kind.APARTMENT:
            floors = ("au rez-de-chaussée", "au 1er étage")
            floor = truth["floor"]
            level = floors[floor] if floor < 2 else f"au {floor}e étage"
            yield f"Il se trouve {level} d'une petite copropriété."
        if truth["parking_spaces"]:
            yield "Un garage complète le bien."
        yield dice.choice(
            (
                "Écoles et transports à dix minutes à pied.",
                "Un arrêt de bus dessert la rue.",
                "Marché le samedi matin sur la place.",
            )
        )
        yield f"Dépenses annuelles d'énergie estimées entre {' et '.join(self._bills)}."

    @property
    def _bills(self) -> tuple[str, str]:
        """What its diagnosis says: the same two figures at every agency."""
        truth = self._all
        cost = truth["living_area"] * (5 + 4 * "ABCDEFG".index(truth["energy_class"]))
        low = round(cost * self._dice("diagnosis").uniform(0.9, 1.1) / 10) * 10
        return euros(low), euros(round(low * 1.36 / 10) * 10)
