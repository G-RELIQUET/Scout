"""French words for what the pages show: the facts of a listing, its title, its town."""

from collections.abc import Callable, Mapping, Sequence, Set
from enum import StrEnum
from typing import Any

from scout.core.french import bare, euros, number
from scout.core.listing import LABELS, Facts, Kind, Listing, Origin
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
to place the property, often in the middle of its town, and would pass for its address. So is
``sale_unsure``: it is a doubt, that the criterion on the kind of sale tells.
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
    """What the site calls it, else « Maison ».

    Without the town, the areas and the rooms at its end, when they are those that the page writes
    just below: « Maison à vendre 5 pièces 120 m² Nantes (44000) » gives « Maison ».
    """
    words = listing.title.split()
    if bare(" ".join(words[:2])) == "a vendre":
        words = words[2:]
    plain = [bare(word) for word in words]
    first = next((rank for rank, word in enumerate(plain) if word), len(plain))
    words, plain = words[first:], plain[first:]  # « À vendre : maison » starts at « maison »
    below = _below(listing.known)
    end = kept = len(words)
    while end := _before(plain, end, below):
        alone = end == 1 and plain[0] in _NAMES
        if alone or words[end] in _JOINTS or words[end - 1][-1] in _MARKS:
            kept = end
    if kept < len(words):
        name = " ".join(words[:kept]).rstrip(_MARKS)
        return name.capitalize() if bare(name) in _NAMES else name[0].upper() + name[1:]
    kind = listing.known.kind
    return listing.title.strip(_MARKS) or (
        "Bien" if kind in (None, Kind.OTHER) else LABELS[kind].capitalize()
    )


_NAMES = frozenset(("maison", "villa", "appartement", "studio", "terrain", "immeuble"))
_MARKS = " ,;:-–|"
_JOINTS = frozenset(("à", *_MARKS))  # « Maison de ville à Nantes », never « près de Nantes »
_LONGEST = 8  # words: « Saint Remy en Bouzemont Saint Genest et Isson »


def _before(plain: Sequence[str], end: int, below: Set[str]) -> int:
    """Where the words that end there and that the page writes below start. 0: there are none.

    Never a pattern that repeats itself: a title made for it would hold the page for ever.
    """
    for start in range(max(1, end - _LONGEST), end):
        if " ".join(filter(None, plain[start:end])) in below:
            return start
    return 0


def _below(known: Facts) -> Set[str]:
    """What the page writes under the title, in the words of ``bare``. A mark alone says nothing."""
    said = {"", "a", "a vendre", bare(known.city or ""), bare(known.postcode or "")}
    for area in filter(None, (known.living_area, known.land_area)):
        for figure in (bare(number(area)), f"{area:.0f}"):
            said |= {f"{figure} m2", f"{figure}m2"}
    if known.rooms:
        said |= {f"{known.rooms} {word}" for word in ("piece", "pieces")}
        said |= {f"{letter}{known.rooms}" for letter in "tf"}
    if known.bedrooms:
        said |= {f"{known.bedrooms} {word}" for word in ("chambre", "chambres")}
    return said


def of(place: str) -> str:
    """« de Nantes », « d'Angers », « du Mans », « des Sables-d'Olonne »."""
    article, _, rest = place.partition(" ")
    if article in _CONTRACTED:
        return f"{_CONTRACTED[article]} {rest}"
    return f"d'{place}" if bare(place)[:1] in tuple("aeiouy") else f"de {place}"
