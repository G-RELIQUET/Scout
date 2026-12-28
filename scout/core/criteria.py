"""The search: 39 criteria, three levels, the trips that count, free wishes.

``CRITERIA`` is the single list behind the form, the rules, the facts Claude is
asked for and docs/criteres.md. A test compares it with that document.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from scout.core import listing
from scout.core.codec import from_plain, to_plain
from scout.core.errors import CriteriaError, ToFix


class Level(StrEnum):
    REQUIRED = "required"  # « Obligatoire » : discards a listing that fails it
    WISHED = "wished"  # « Souhaité » : raises the score, never discards
    IGNORED = "ignored"  # « Indifférent » : the starting value


# --- Settings: what can be asked of a criterion ---------------------------------


@dataclass(frozen=True, slots=True)
class Commune:
    insee: str
    name: str
    postcode: str


@dataclass(frozen=True, slots=True)
class Place:
    """A point chosen by the user: the centre of a town, or an address."""

    label: str
    latitude: float
    longitude: float
    insee: str | None = None  # of the town that holds it, when it is known


class TravelMode(StrEnum):
    CAR = "car"
    WALK = "walk"


@dataclass(frozen=True, slots=True)
class Between:
    """From ``minimum`` to ``maximum``, both included. At least one is set."""

    minimum: float | None = None
    maximum: float | None = None


@dataclass(frozen=True, slots=True)
class OneOf:
    """Any of these values will do."""

    values: frozenset[str]


@dataclass(frozen=True, slots=True)
class NoneOf:
    """Not one of these values."""

    values: frozenset[str]


@dataclass(frozen=True, slots=True)
class Present:
    """The listing has it, at least this large when ``minimum`` is set."""

    minimum: float | None = None


@dataclass(frozen=True, slots=True)
class WantedOrRefused:
    wanted: bool


@dataclass(frozen=True, slots=True)
class FloorRange:
    minimum: int | None = None
    maximum: int | None = None
    not_ground_floor: bool = False
    top_floor: bool = False


@dataclass(frozen=True, slots=True)
class FromFloor:
    """Needed from this floor up."""

    floor: int


@dataclass(frozen=True, slots=True)
class WorstClass:
    """This class or a better one."""

    worst: listing.EnergyClass


@dataclass(frozen=True, slots=True)
class Communes:
    communes: tuple[Commune, ...]


@dataclass(frozen=True, slots=True)
class Within:
    center: Place
    kilometers: float


@dataclass(frozen=True, slots=True)
class Words:
    """Whole words or expressions, looked for without case or accents."""

    required: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = ()


Setting = (
    Between
    | OneOf
    | NoneOf
    | Present
    | WantedOrRefused
    | FloorRange
    | FromFloor
    | WorstClass
    | Communes
    | Within
    | Words
)


# --- The list -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CriterionSpec:
    key: str
    label: str  # French, exactly as in docs/criteres.md
    group: str  # French section title, exactly as in docs/criteres.md
    setting: type
    choices: type[StrEnum] | None = None  # for ``OneOf`` and ``NoneOf``
    bounds: tuple[str, ...] = ()  # which ends the form offers, for ``Between`` and ``Present``
    unit: str = ""
    judged_from: int = 2  # first milestone able to judge it
    described: bool = True  # the description may tell. False: a field does, or nobody

    @property
    def private(self) -> bool:
        """Whether its limits, and the reasons that quote them, stay on this computer."""
        return self.group in (_PLACE, _BUDGET) or self.key == "market_gap"

    @property
    def passing(self) -> bool:
        """Whether its finding may change from one day to the next, for a listing that doesn't."""
        return self.key in ("price_drop", "age")

    @property
    def options(self) -> tuple[StrEnum, ...]:
        """What the form offers. ``OTHER`` is a fact, never something to ask for.

        Rentals are for later: until then, Scout only collects sales.
        """
        return tuple(c for c in self.choices or () if c.name not in ("OTHER", "RENT"))


_BOTH = ("minimum", "maximum")
_MIN = ("minimum",)
_MAX = ("maximum",)

_PROJECT = "Projet"
_PLACE = "Localisation"
_BUDGET = "Budget"
_SIZE = "Surfaces et pièces"
_OUTSIDE = "Extérieur"
_ANNEXES = "Stationnement et annexes"
_FLAT = "Appartement et copropriété"
_ENERGY = "Énergie et bâti"
_RISK = "Risques et marché"
_AD = "Annonce"

_SPECS = (
    CriterionSpec(
        "transaction", "Transaction", _PROJECT, OneOf, listing.Transaction, described=False
    ),
    CriterionSpec("kind", "Type de bien", _PROJECT, OneOf, listing.Kind, described=False),
    CriterionSpec("detached", "Maison individuelle", _PROJECT, Present),
    CriterionSpec("newness", "Ancien ou neuf", _PROJECT, OneOf, listing.Newness),
    CriterionSpec("condition", "État et travaux", _PROJECT, OneOf, listing.Condition),
    CriterionSpec("sale_forms", "Ventes à exclure", _PROJECT, NoneOf, listing.SaleForm),
    CriterionSpec("cities", "Villes", _PLACE, Communes, described=False),
    CriterionSpec("radius", "Rayon", _PLACE, Within, unit="km", described=False),
    CriterionSpec("excluded_cities", "Communes exclues", _PLACE, Communes, described=False),
    CriterionSpec("price", "Prix", _BUDGET, Between, bounds=_BOTH, unit="€", described=False),
    CriterionSpec("price_margin", "Marge de négociation", _BUDGET, Between, bounds=_MAX, unit="%"),
    CriterionSpec("price_per_m2", "Prix au m²", _BUDGET, Between, bounds=_MAX, unit="€/m²"),
    CriterionSpec("price_drop", "Baisse de prix", _BUDGET, Present, described=False),
    CriterionSpec(
        "condo_fees", "Charges de copropriété", _BUDGET, Between, bounds=_MAX, unit="€/an"
    ),
    CriterionSpec("living_area", "Surface habitable", _SIZE, Between, bounds=_BOTH, unit="m²"),
    CriterionSpec("land_area", "Surface du terrain", _SIZE, Between, bounds=_BOTH, unit="m²"),
    CriterionSpec("rooms", "Pièces", _SIZE, Between, bounds=_BOTH),
    CriterionSpec("bedrooms", "Chambres", _SIZE, Between, bounds=_BOTH),
    CriterionSpec("bathrooms", "Salles de bain ou d'eau", _SIZE, Between, bounds=_MIN),
    CriterionSpec(
        "single_level",
        "Plain-pied, ou chambre au rez-de-chaussée",
        _SIZE,
        Present,
        judged_from=4,  # only descriptions tell
    ),
    CriterionSpec("garden", "Jardin", _OUTSIDE, Present, bounds=_MIN, unit="m²"),
    CriterionSpec("outdoor_spaces", "Balcon, terrasse, loggia", _OUTSIDE, Present),
    CriterionSpec("pool", "Piscine", _OUTSIDE, WantedOrRefused),
    CriterionSpec("orientations", "Exposition", _OUTSIDE, OneOf, listing.Orientation),
    CriterionSpec("views", "Vue", _OUTSIDE, OneOf, listing.View, judged_from=4),
    CriterionSpec("parking", "Garage, parking, box", _ANNEXES, Present, bounds=_MIN, unit="places"),
    CriterionSpec("storage_rooms", "Cave, sous-sol, grenier", _ANNEXES, Present),
    CriterionSpec("floor", "Étage", _FLAT, FloorRange),
    CriterionSpec("lift", "Ascenseur", _FLAT, FromFloor),
    CriterionSpec("energy_class", "Classe énergie (DPE)", _ENERGY, WorstClass, listing.EnergyClass),
    CriterionSpec("ghg_class", "Classe climat (GES)", _ENERGY, WorstClass, listing.EnergyClass),
    CriterionSpec("heating", "Chauffage", _ENERGY, OneOf, listing.Heating),
    CriterionSpec("year_built", "Année de construction", _ENERGY, Between, bounds=_BOTH),
    CriterionSpec("risks", "Risques", _RISK, NoneOf, listing.Risk, judged_from=7, described=False),
    CriterionSpec(
        "market_gap",
        "Écart avec le marché",
        _RISK,
        Between,
        bounds=_MAX,
        unit="%",
        judged_from=7,
        described=False,
    ),
    CriterionSpec("seller", "Vendeur", _AD, OneOf, listing.Seller, described=False),
    CriterionSpec("words", "Mots obligatoires ou interdits", _AD, Words),
    CriterionSpec("with_photos", "Avec photos seulement", _AD, Present, described=False),
    CriterionSpec(
        "age", "Ancienneté de l'annonce", _AD, Between, bounds=_MAX, unit="jours", described=False
    ),
)

CRITERIA: Mapping[str, CriterionSpec] = {spec.key: spec for spec in _SPECS}

PLACE_KEYS = ("cities", "radius")
"""One of them is required, or else a trip: a search always says where."""


# --- The trips --------------------------------------------------------------------

MINUTES = (*range(5, 61, 5), 75, 90, 105, 120, 150, 180)
"""The travel times that Scout can tell apart. See ``scout/core/travel.py``."""

MOST_TRIPS = 5


@dataclass(frozen=True, slots=True)
class Trip:
    """A place that counts for the user: how long it takes to come to it from a home is shown
    on each one. It may also be judged, like a criterion."""

    name: str  # in their own words: « Travail »
    to: Place
    by: TravelMode = TravelMode.CAR
    minutes: int | None = None  # at most, one of ``MINUTES``
    level: Level = Level.IGNORED  # which only shows the time
    strict: bool = False  # see ``Criterion``


# --- The search -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Criterion:
    key: str
    level: Level
    setting: Setting  # kept while ignored, so that the form remembers it
    strict: bool = False  # required and not stated: discard instead of « à vérifier »

    @property
    def spec(self) -> CriterionSpec:
        return CRITERIA[self.key]


@dataclass(frozen=True, slots=True)
class Search:
    name: str
    criteria: tuple[Criterion, ...] = ()
    wishes: tuple[str, ...] = ()  # free text, weighed by Claude
    active: bool = True
    trips: tuple[Trip, ...] = ()
    id: int | None = field(default=None, compare=False)

    def get(self, key: str) -> Criterion | None:
        """The criterion if the user set it, whatever its level."""
        return next((c for c in self.criteria if c.key == key), None)

    def problems(self) -> list[ToFix]:
        """Everything to fix. Empty when the search can run."""
        found = [] if self.name.strip() else [ToFix("name", "Donnez un nom à cette recherche.")]
        counts = Counter(c.key for c in self.criteria)
        found += [
            ToFix(key, f"« {CRITERIA[key].label} » est réglé deux fois.")
            for key, n in counts.items()
            if n > 1
        ]
        for criterion in self.criteria:
            if criterion.level is not Level.IGNORED:
                found += _setting_problems(criterion)
        found += _trip_problems(self.trips)

        def required(key: str) -> Setting | None:
            criterion = self.get(key)
            return criterion.setting if criterion and criterion.level is Level.REQUIRED else None

        if required("kind") is None:
            found.append(ToFix("kind", "Indiquez au moins un type de bien."))
        is_near = any(trip.level is Level.REQUIRED for trip in self.trips)
        if not is_near and all(required(key) is None for key in PLACE_KEYS):
            text = "Indiquez une ville, un rayon ou un trajet, en « obligatoire »."
            found.append(ToFix(PLACE_KEYS[0], text))
        price = required("price")
        if not isinstance(price, Between) or not price.maximum:  # zero buys nothing
            found.append(ToFix("price", "Indiquez un prix maximum."))
        return found

    def to_plain(self) -> dict[str, Any]:
        """JSON-ready, without the id: used by the database, the API and the export."""
        return {
            "name": self.name,
            "active": self.active,
            "wishes": list(self.wishes),
            "trips": to_plain(self.trips),
            "criteria": [
                {
                    "key": c.key,
                    "level": c.level.value,
                    "strict": c.strict,
                    "setting": to_plain(c.setting),
                }
                for c in self.criteria
            ],
        }

    @classmethod
    def from_plain(cls, data: Any, *, id: int | None = None) -> "Search":
        """The inverse of ``to_plain``. Anything unreadable: ``CriteriaError``.

        Reads an incomplete search without complaint: ``problems()`` judges it.
        """
        try:
            criteria = tuple(_read_criterion(item) for item in data["criteria"])
            return cls(
                name=from_plain(str, data["name"]),
                criteria=criteria,
                trips=from_plain(tuple[Trip, ...], data.get("trips", [])),
                wishes=from_plain(tuple[str, ...], data.get("wishes", [])),
                active=from_plain(bool, data.get("active", True)),
                id=id,
            )
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise CriteriaError(
                "Cette recherche est illisible. Recréez-la dans « Ma recherche »."
            ) from error


def _read_criterion(item: Mapping[str, Any]) -> Criterion:
    spec = CRITERIA[item["key"]]
    return Criterion(
        key=spec.key,
        level=Level(item["level"]),
        setting=from_plain(spec.setting, item["setting"]),
        strict=from_plain(bool, item.get("strict", False)),
    )


def _setting_problems(criterion: Criterion) -> list[ToFix]:
    problem = _setting_problem(criterion.spec, criterion.setting)
    return [ToFix(criterion.key, f"« {criterion.spec.label} » : {problem}")] if problem else []


def _setting_problem(spec: CriterionSpec, setting: Setting) -> str | None:
    if not isinstance(setting, spec.setting):
        return "réglage inattendu."
    match setting:
        case Between(minimum=low, maximum=high):
            if (low is not None and "minimum" not in spec.bounds) or (
                high is not None and "maximum" not in spec.bounds
            ):
                return "réglage inattendu."
            if low is None and high is None:
                return "indiquez une valeur."
            if (low or 0) < 0 or (high or 0) < 0:
                return "la valeur ne peut pas être négative."
            if low is not None and high is not None and low > high:
                return "le minimum dépasse le maximum."
        case Present(minimum=low) if low is not None:
            if "minimum" not in spec.bounds:
                return "réglage inattendu."
            if low < 0:
                return "la valeur ne peut pas être négative."
        case FloorRange(minimum=low, maximum=high):
            if setting == FloorRange():
                return "indiquez une valeur."
            if low is not None and high is not None and low > high:
                return "le minimum dépasse le maximum."
        case FromFloor(floor=floor) if floor < 0:
            return "l'étage ne peut pas être négatif."
        case OneOf(values=values) | NoneOf(values=values):
            if not values or not values <= set(spec.options):
                return "choisissez au moins une valeur de la liste."
        case Communes(communes=()):
            return "ajoutez au moins une commune."
        case Within(kilometers=distance) if distance <= 0:
            return "la distance doit dépasser zéro."
        case Words(required=(), forbidden=()):
            return "ajoutez au moins un mot."
    return None


def _trip_problems(trips: tuple[Trip, ...]) -> list[ToFix]:
    """The key of each one names its trip: « trip:0 » for the first."""
    found = []
    if len(trips) > MOST_TRIPS:
        found.append(ToFix(f"trip:{MOST_TRIPS}", f"{MOST_TRIPS} trajets au plus."))
    names = Counter(trip.name.strip().casefold() for trip in trips)
    for place, trip in enumerate(trips):
        name = trip.name.strip()
        if not name:
            text = "Donnez un nom à ce trajet, par exemple « Travail »."
        elif names[name.casefold()] > 1:
            text = f"Deux trajets s'appellent « {name} ». Donnez-leur des noms différents."
        elif trip.minutes is not None and trip.minutes not in MINUTES:
            text = f"« {name} » : choisissez une durée de la liste."
        elif trip.minutes is None and trip.level is not Level.IGNORED:
            text = f"« {name} » : indiquez la durée à ne pas dépasser."
        else:
            continue
        found.append(ToFix(f"trip:{place}", text))
    return found
