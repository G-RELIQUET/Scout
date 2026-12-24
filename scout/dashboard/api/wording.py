"""French words for what the pages show: the facts of a listing, its title, its town."""

from collections.abc import Callable, Mapping
from enum import StrEnum
from typing import Any

from scout.core.french import bare, euros, number
from scout.core.listing import LABELS, Kind, Listing, Origin
from scout.dashboard.schemas import FactLine

_ORIGINS = {
    Origin.FIELD: "champ de l'annonce",
    Origin.TEXT: "lu dans le texte",
    Origin.WORDS: "lu dans le texte",
    Origin.ADDRESS: "adresse de la page",
    Origin.PUBLIC: "données publiques",
}
_CONTRACTED = {"Le": "du", "Les": "des"}


def _yes_or_no(value: bool) -> str:
    return "oui" if value else "non"


def _area(value: float) -> str:
    return f"{number(value)}\u202fm²"


def _floor(value: int) -> str:
    return str(value) if value else "rez-de-chaussée"


def _choice(value: StrEnum) -> str:
    return LABELS[value]


def _choices(values: frozenset[StrEnum]) -> str:
    """« sud, ouest », always in the same order. Empty means « stated: none »."""
    ranked = sorted(values, key=lambda value: list(type(value)).index(value))
    return ", ".join(map(_choice, ranked)) or "non"


FACTS: Mapping[str, tuple[str, Callable[[Any], str]]] = {
    "price": ("Prix", euros),
    "condo_fees": ("Charges de copropriété", lambda value: f"{euros(value)} par an"),
    "living_area": ("Surface habitable", _area),
    "land_area": ("Surface du terrain", _area),
    "rooms": ("Pièces", number),
    "bedrooms": ("Chambres", number),
    "bathrooms": ("Salles de bain ou d'eau", number),
    "single_level": ("Plain-pied, ou chambre au rez-de-chaussée", _yes_or_no),
    "floor": ("Étage", _floor),
    "top_floor": ("Dernier étage", _yes_or_no),
    "lift": ("Ascenseur", _yes_or_no),
    "energy_class": ("DPE", _choice),
    "ghg_class": ("GES", _choice),
    "heating": ("Chauffage", _choices),
    "garden": ("Jardin", _yes_or_no),
    "garden_area": ("Surface du jardin", _area),
    "outdoor_spaces": ("Balcon, terrasse, loggia", _choices),
    "pool": ("Piscine", _yes_or_no),
    "orientations": ("Exposition", _choices),
    "views": ("Vue", _choices),
    "parking_spaces": ("Garage, parking, box", number),
    "storage_rooms": ("Cave, sous-sol, grenier", _choices),
    "kind": ("Type de bien", _choice),
    "detached": ("Maison individuelle", _yes_or_no),
    "sale_forms": ("Type de vente", lambda forms: _choices(forms) if forms else "classique"),
    "condition": ("État", _choice),
    "year_built": ("Année de construction", str),
    "newness": ("Ancien ou neuf", _choice),
    "seller": ("Vendeur", _choice),
    "photo_count": ("Photos", number),
}
"""The name of each fact and how to write it, in the order that a buyer looks at them.

Left out on purpose: the town and its postcode, for the page starts with them, the transaction,
for Scout only follows sales, and ``insee``, ``latitude`` and ``longitude``. These only help Scout
to place the property, often in the middle of its town, and would pass for its address.
"""


def facts(listing: Listing) -> list[FactLine]:
    """One line for each fact stated. When two origins give it, the most trusted one."""
    best = {f.name: f for origin in reversed(Origin) for f in listing.facts if f.origin is origin}
    return [
        FactLine(
            name=name,
            label=label,
            text=write(best[name].value),
            origin=_ORIGINS[best[name].origin],
            quote=best[name].quote,
        )
        for name, (label, write) in FACTS.items()
        if name in best
    ]


def title(listing: Listing) -> str:
    """The one of the site, else « Maison ». The page writes the town beside it."""
    kind = listing.known.kind
    name = "Bien" if kind in (None, Kind.OTHER) else LABELS[kind].capitalize()
    return listing.title.strip() or name


def of(place: str) -> str:
    """« de Nantes », « d'Angers », « du Mans », « des Sables-d'Olonne »."""
    article, _, rest = place.partition(" ")
    if article in _CONTRACTED:
        return f"{_CONTRACTED[article]} {rest}"
    return f"d'{place}" if bare(place)[:1] in tuple("aeiouy") else f"de {place}"
