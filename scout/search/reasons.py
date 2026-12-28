"""The words of a judgment, in French, for a buyer and not for a technician.

What the listing says, then what was asked: « 4 pièces, 5 demandées au minimum ». In
lower case, because ``scout.search.rules`` writes the capital.
"""

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from scout.core.criteria import MINUTES, Trip
from scout.core.french import euros, in_short, measure, number, percent
from scout.core.geo import Towns
from scout.core.listing import (
    LABELS,
    Condition,
    Facts,
    Heating,
    Kind,
    Newness,
    Orientation,
    OutdoorSpace,
    SaleForm,
    Seller,
    StorageRoom,
    Transaction,
    View,
)
from scout.core.market import beside_the_sales
from scout.core.mentions import SAID
from scout.core.risks import Danger
from scout.core.travel import BY, Ride

WHATEVER = "non précisé, mais tous les choix vous conviennent"
NOT_A_WORD = "l'annonce ne parle de rien de ce que vous excluez"

SILENCE: Mapping[str, str] = {
    "transaction": "achat ou location non précisé",
    "kind": "type de bien non précisé",
    "detached": "mitoyenneté non précisée",
    "newness": "ancien ou neuf non précisé",
    "condition": "état non précisé",
    "sale_forms": "type de vente non précisé",
    "cities": "commune non précisée",
    "radius": "commune non précisée",
    "excluded_cities": "commune non précisée",
    "price": "prix non précisé",
    "price_per_m2": "prix au m² non précisé",
    "price_drop": "prix non précisé",
    "condo_fees": "charges de copropriété non précisées",
    "living_area": "surface habitable non précisée",
    "land_area": "surface du terrain non précisée",
    "rooms": "nombre de pièces non précisé",
    "bedrooms": "nombre de chambres non précisé",
    "bathrooms": "nombre de salles de bain ou d'eau non précisé",
    "single_level": "plain-pied ou chambre au rez-de-chaussée non précisé",
    "garden": "jardin non précisé",
    "outdoor_spaces": "balcon, terrasse ou loggia non précisé",
    "pool": "piscine non précisée",
    "orientations": "exposition non précisée",
    "views": "vue non précisée",
    "parking": "stationnement non précisé",
    "storage_rooms": "cave, sous-sol ou grenier non précisé",
    "floor": "étage non précisé",
    "lift": "ascenseur non précisé",
    "energy_class": "DPE non précisé",
    "ghg_class": "GES non précisé",
    "heating": "chauffage non précisé",
    "year_built": "année de construction non précisée",
    "risks": "risques non précisés",
    "market_gap": "prix du marché non précisé",
    "seller": "vendeur non précisé",
    "words": "texte de l'annonce non lu",
    "with_photos": "photos non précisées",
    "age": "date de publication non précisée",
}
"""By criterion, for a listing that says nothing about it."""


def to_read(key: str) -> str:
    """Before the sentence that speaks of it: « stationnement à vérifier, le texte dit : »."""
    return f"{SILENCE[key].partition(' non précisé')[0]} à vérifier, {SAID}"


def listed(names: Collection[str], link: str) -> str:
    """« sud », « sud et ouest », « gaz, électrique ou bois »."""
    *first, last = names or [""]
    return f"{', '.join(first)} {link} {last}" if first else last


def quoted(words: Iterable[str], link: str) -> str:
    return listed([f"« {word} »" for word in words], link)


def rounded(value: float, limit: float | None) -> float:
    """With as few decimals as it takes to stay on its side of the limit."""
    for decimals in range(3):
        shown = round(value, decimals)
        if limit is None or (shown > limit) == (value > limit):
            return shown
    return value


def rank(floor: int) -> str:
    """« 1er », « 2e », after which « étage » may be left out."""
    if floor < 1:
        return "rez-de-chaussée" if floor == 0 else "sous-sol"
    return "1er" if floor == 1 else f"{floor}e"


def storey(floor: int) -> str:
    return f"{rank(floor)} étage" if floor > 0 else rank(floor)


def days(count: int) -> str:
    return f"{count} jour{'s' if count > 1 else ''}" if count else "moins d'un jour"


# --- Figures ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Scale:
    """The words around a figure. ``{}`` is the one asked for, and ``{s}`` its plural."""

    say: Callable[[Any], str]  # the figure of the listing: « 4 pièces »
    limit: Callable[[Any], str]  # the one asked for: « 5 »
    enough: str = "pour {} demandé{s}"
    not_too_much: str = "pour {} au maximum"
    too_little: str = "{} demandé{s} au minimum"
    too_much: str = "{} demandé{s} au maximum"
    between: str = "entre {} et {}"

    def fill(self, phrase: str, limit: float) -> str:
        return phrase.format(self.limit(limit), s="s" if limit >= 2 else "")


def _area(before: str = "") -> Scale:
    return Scale(lambda area: f"{before}{measure(area, 'm²')}", lambda area: measure(area, "m²"))


def _count(noun: str, rest: str = "") -> Scale:
    """« aucune chambre », « 1 chambre », « 2 chambres ». For feminine nouns."""
    return Scale(
        lambda count: f"{count or 'aucune'} {noun}{'s' if count > 1 else ''}{rest}",
        number,
        enough="pour {} demandée{s}",
        too_little="{} demandée{s} au minimum",
        too_much="{} demandée{s} au maximum",
    )


def _money(say: Callable[[float], str], limit: Callable[[float], str] = euros) -> Scale:
    return Scale(
        say,
        limit,
        enough="pour {} au minimum",
        too_little="en dessous de {}",
        too_much="au-dessus de {}",
    )


def _per_m2(price: float) -> str:
    return measure(price, "€/m²")


PRICE = _money(euros)
PRICE_PER_M2 = _money(_per_m2, _per_m2)
CONDO_FEES = _money(lambda fees: f"{euros(fees)} par an")
LIVING_AREA = _area()
LAND_AREA = _area("terrain de ")
GARDEN_AREA = _area("jardin de ")
LAND_FOR_GARDEN = replace(
    LAND_AREA,
    enough="pour un jardin de {} demandé",
    too_little="jardin de {} demandé au minimum",
)
ROOMS = _count("pièce")
BEDROOMS = _count("chambre")
BATHROOMS = _count("salle", " de bain ou d'eau")
PARKING = _count("place", " de stationnement")
PHOTOS = _count("photo")
YEAR_BUILT = Scale(
    lambda year: f"construction de {year}",
    lambda year: f"{year:.0f}",
    enough="pour {} au plus tôt",
    not_too_much="pour {} au plus tard",
    too_little="avant {}",
    too_much="après {}",
)
FLOOR = Scale(
    storey,
    rank,
    enough="pour {} au minimum",
    too_little="{} demandé au minimum",
    too_much="{} demandé au maximum",
    between="entre le {} et le {}",
)
DISTANCE = Scale(
    lambda away: f"environ {measure(away, 'km')}",
    lambda limit: measure(limit, "km"),
    too_much="{} au maximum",
)
AGE = Scale(lambda count: f"en ligne depuis {days(count)}", number, too_much="{} au maximum")


def gap(share: float, limit: float) -> str:
    """« 8 % de plus que les ventes récentes, 5 % au maximum ». ``share``: 0.08 for 8 %."""
    shown = rounded(share * 100, limit)
    said = beside_the_sales(shown)
    return f"{said}, {percent(limit)} au maximum" if shown > 0 else said


def ride(trip: Trip, taken: Ride) -> str:
    """« Travail : 45 min en voiture, 30 min au maximum »."""
    about = "environ " if taken.margin else ""
    said = (
        f"{about}{in_short(taken.minutes)}" if taken.minutes else f"plus de {in_short(MINUTES[-1])}"
    )
    said = f"{trip.name} : {said} {BY[trip.by]}"
    if trip.minutes is None:
        return said
    limit = in_short(trip.minutes)
    match taken.within(trip.minutes):
        case True:
            return f"{said}, pour {limit} au maximum"
        case False:
            return f"{said}, {limit} au maximum"
    return f"{said}, trop près de {limit} pour trancher sans l'adresse exacte"


def dangers(them: Iterable[Danger]) -> str:
    """« inondation (exposition forte) et pollution »."""
    said = [f"{one.name} ({one.level})" if one.level else one.name for one in them]
    return listed(said, "et")


def in_a_line(known: Facts, towns: Towns) -> str:
    """« Maison, Rezé, 112 m², terrain de 640 m², 5 pièces, DPE C, 389 000 € », for Claude.

    In Scout's words alone, whatever a site wrote: the name of a town is that of the map.
    """
    names = {town.name for town in towns.of(known)}
    said = [
        LABELS.get(known.kind, "bien"),
        *(names if len(names) == 1 else ()),
        *(
            say(value)
            for value, say in (
                (known.living_area, LIVING_AREA.say),
                (known.land_area, LAND_AREA.say),
                (known.rooms, ROOMS.say),
                (known.bedrooms, BEDROOMS.say),
                (known.floor, FLOOR.say),
                (known.year_built, YEAR_BUILT.say),
                (known.energy_class, "DPE {}".format),
                (known.ghg_class, "GES {}".format),
                (known.price, PRICE.say),
            )
            if value is not None
        ),
    ]
    line = ", ".join(said)
    return line[:1].upper() + line[1:]


# --- Lists ------------------------------------------------------------------------

_ENDINGS = {
    "location": "e",
    "maison": "e",
    "gros travaux": "s",
    "vue dégagée": "e",
    "vue sans vis-à-vis": "e",
    "pompe à chaleur": "e",
    "nue-propriété": "e",
    "enchères": "es",
    "résidence gérée": "e",
}
"""Of « demandé » or « précisé », after a name that is feminine or plural."""


@dataclass(frozen=True, slots=True)
class Choices:
    """The words of a criterion whose values come from a list."""

    names: Mapping[StrEnum, str]  # in the order of the form
    noun: str = ""  # before what the listing says: « exposition »
    none: str = ""  # for a set that is known to be empty

    def say(self, held: Collection[str]) -> str:
        """« exposition sud et ouest »."""
        return self.noun + listed(self._of(held), "et") if held else self.none

    def ask(self, wanted: Collection[str]) -> str:
        """« sud ou ouest demandé »."""
        return self._agree(wanted, "demandé")

    def leave_open(self, asked: Collection[str]) -> str:
        """« viager ou enchères non précisées »."""
        return self._agree(asked, "non précisé")

    def _agree(self, choices: Collection[str], ending: str) -> str:
        names = listed(self._of(choices), "ou")
        return f"{names} {ending}{_ENDINGS.get(names.rpartition(' ou ')[2], '')}"

    def _of(self, choices: Collection[str]) -> list[str]:
        return [name for choice, name in self.names.items() if choice in choices]


def _names(choices: type[StrEnum], **better: str) -> dict[StrEnum, str]:
    return {choice: better.get(choice.name, LABELS[choice]) for choice in choices}


TRANSACTION = Choices(_names(Transaction))
KIND = Choices(_names(Kind, OTHER="autre type de bien"))
NEWNESS = Choices(_names(Newness))
CONDITION = Choices(_names(Condition))
SALE_FORMS = Choices(_names(SaleForm), none="vente classique")
OUTDOOR_SPACES = Choices(_names(OutdoorSpace), none="ni balcon, ni terrasse, ni loggia")
ORIENTATIONS = Choices(_names(Orientation), "exposition ", "pas d'exposition particulière")
VIEWS = Choices(
    _names(View, OPEN="vue dégagée", NOT_OVERLOOKED="vue sans vis-à-vis"),
    none="pas de vue particulière",
)
STORAGE_ROOMS = Choices(_names(StorageRoom), none="ni cave, ni sous-sol, ni grenier")
HEATING = Choices(_names(Heating, OTHER="d'un autre type"), "chauffage ", "pas de chauffage")
SELLER = Choices(_names(Seller), "vendeur ")

# Said when the listing has it, and when it states that it has not.
DETACHED = ("maison individuelle", "maison mitoyenne")
SINGLE_LEVEL = (
    "plain-pied ou chambre au rez-de-chaussée",
    "ni plain-pied, ni chambre au rez-de-chaussée",
)
POOL = ("piscine", "pas de piscine")
