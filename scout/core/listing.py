"""What Scout knows about a listing.

A *fact* is one piece of information with its origin. ``None`` always means
"the listing does not say": never a guess, never a default.
"""

from collections.abc import Iterable
from dataclasses import dataclass, fields
from datetime import datetime
from enum import StrEnum
from functools import cache
from typing import Any, get_type_hints

from scout.core.codec import from_plain


class Transaction(StrEnum):
    SALE = "sale"
    RENT = "rent"


class Kind(StrEnum):
    HOUSE = "house"
    APARTMENT = "apartment"
    LAND = "land"
    BUILDING = "building"
    OTHER = "other"  # parking, shop, office: known, and never searched for


class Newness(StrEnum):
    EXISTING = "existing"
    NEW = "new"


class Condition(StrEnum):
    RENOVATED = "renovated"
    GOOD = "good"
    TO_REFRESH = "to_refresh"
    MAJOR_WORKS = "major_works"


class SaleForm(StrEnum):
    """Sales that differ from an ordinary one."""

    LIFE_ANNUITY = "life_annuity"
    BARE_OWNERSHIP = "bare_ownership"
    AUCTION = "auction"
    TENANTED = "tenanted"
    MANAGED_RESIDENCE = "managed_residence"


class OutdoorSpace(StrEnum):
    BALCONY = "balcony"
    TERRACE = "terrace"
    LOGGIA = "loggia"


class Orientation(StrEnum):
    NORTH = "north"
    EAST = "east"
    SOUTH = "south"
    WEST = "west"


class View(StrEnum):
    OPEN = "open"
    NOT_OVERLOOKED = "not_overlooked"


class StorageRoom(StrEnum):
    CELLAR = "cellar"
    BASEMENT = "basement"
    ATTIC = "attic"


class Heating(StrEnum):
    GAS = "gas"
    HEAT_PUMP = "heat_pump"
    ELECTRIC = "electric"
    WOOD = "wood"
    COLLECTIVE = "collective"
    OTHER = "other"


class EnergyClass(StrEnum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    E = "E"
    F = "F"
    G = "G"


class Seller(StrEnum):
    PRIVATE = "private"
    PROFESSIONAL = "professional"


class Risk(StrEnum):
    FLOOD = "flood"
    CLAY = "clay"
    POLLUTION = "pollution"


LABELS: dict[StrEnum, str] = {
    Transaction.SALE: "achat",
    Transaction.RENT: "location",
    Kind.HOUSE: "maison",
    Kind.APARTMENT: "appartement",
    Kind.LAND: "terrain",
    Kind.BUILDING: "immeuble",
    Kind.OTHER: "autre",
    Newness.EXISTING: "ancien",
    Newness.NEW: "programme neuf",
    Condition.RENOVATED: "refait",
    Condition.GOOD: "bon état",
    Condition.TO_REFRESH: "à rafraîchir",
    Condition.MAJOR_WORKS: "gros travaux",
    SaleForm.LIFE_ANNUITY: "viager",
    SaleForm.BARE_OWNERSHIP: "nue-propriété",
    SaleForm.AUCTION: "enchères",
    SaleForm.TENANTED: "bien loué",
    SaleForm.MANAGED_RESIDENCE: "résidence gérée",
    OutdoorSpace.BALCONY: "balcon",
    OutdoorSpace.TERRACE: "terrasse",
    OutdoorSpace.LOGGIA: "loggia",
    Orientation.NORTH: "nord",
    Orientation.EAST: "est",
    Orientation.SOUTH: "sud",
    Orientation.WEST: "ouest",
    View.OPEN: "dégagée",
    View.NOT_OVERLOOKED: "sans vis-à-vis",
    StorageRoom.CELLAR: "cave",
    StorageRoom.BASEMENT: "sous-sol",
    StorageRoom.ATTIC: "grenier",
    Heating.GAS: "gaz",
    Heating.HEAT_PUMP: "pompe à chaleur",
    Heating.ELECTRIC: "électrique",
    Heating.WOOD: "bois",
    Heating.COLLECTIVE: "collectif",
    Heating.OTHER: "autre",
    Seller.PRIVATE: "particulier",
    Seller.PROFESSIONAL: "professionnel",
    Risk.FLOOD: "inondation",
    Risk.CLAY: "sols argileux",
    Risk.POLLUTION: "pollution",
    **{letter: letter.value for letter in EnergyClass},
}
"""French name of every choice, in lower case, for the screen and for verdicts."""


class Origin(StrEnum):
    """Where a fact comes from, most trusted first."""

    FIELD = "field"  # structured data of the page
    TEXT = "text"  # the description, read by Claude, always with a quote
    WORDS = "words"  # fixed expressions of the description, always with a quote
    ADDRESS = "address"  # the page address, before the page was opened
    PUBLIC = "public"  # open data


class Channel(StrEnum):
    """How a listing reached Scout. Only ``SITE`` listings are ever opened by Scout."""

    SITE = "site"
    MAIL = "mail"
    EXTENSION = "extension"
    PASTE = "paste"


@dataclass(frozen=True, slots=True, kw_only=True)
class Facts:
    """Everything a criterion of version 1.0 can ask of a listing itself.

    For a set, ``None`` means "not stated" and an empty set means "stated: none".
    """

    transaction: Transaction | None = None
    kind: Kind | None = None
    detached: bool | None = None  # a house that shares no wall with a neighbour
    newness: Newness | None = None
    condition: Condition | None = None
    sale_forms: frozenset[SaleForm] | None = None
    sale_unsure: frozenset[SaleForm] | None = None  # Claude thinks so, its proof is thin
    city: str | None = None
    postcode: str | None = None
    insee: str | None = None
    latitude: float | None = None  # approximate, often the centre of the town
    longitude: float | None = None
    price: int | None = None  # euros, agency fees included
    condo_fees: int | None = None  # euros a year
    living_area: float | None = None  # m²
    land_area: float | None = None  # m²
    rooms: int | None = None
    bedrooms: int | None = None
    bathrooms: int | None = None  # bathrooms and shower rooms together
    single_level: bool | None = None  # one level, or a bedroom on the ground floor
    garden: bool | None = None
    garden_area: float | None = None  # m²
    outdoor_spaces: frozenset[OutdoorSpace] | None = None
    pool: bool | None = None
    orientations: frozenset[Orientation] | None = None
    views: frozenset[View] | None = None
    parking_spaces: int | None = None  # garages, parking spaces and boxes together
    storage_rooms: frozenset[StorageRoom] | None = None
    floor: int | None = None  # 0 is the ground floor
    top_floor: bool | None = None
    lift: bool | None = None
    energy_class: EnergyClass | None = None
    ghg_class: EnergyClass | None = None
    heating: frozenset[Heating] | None = None
    year_built: int | None = None
    seller: Seller | None = None
    photo_count: int | None = None


FACT_NAMES: frozenset[str] = frozenset(f.name for f in fields(Facts))

READ_FACTS = (
    "detached",
    "newness",
    "condition",
    "sale_forms",
    "condo_fees",
    "living_area",
    "land_area",
    "rooms",
    "bedrooms",
    "bathrooms",
    "single_level",
    "garden",
    "garden_area",
    "outdoor_spaces",
    "pool",
    "orientations",
    "views",
    "parking_spaces",
    "storage_rooms",
    "floor",
    "top_floor",
    "lift",
    "energy_class",
    "ghg_class",
    "heating",
    "year_built",
)
"""What a description may tell. All of them are looked for, whatever the search asks: a
criterion added later needs no second reading."""


@cache
def fact_type(name: str) -> Any:
    """The type of a fact, ``None`` excluded by ``Fact``. Unknown name: ``ValueError``."""
    if name not in FACT_NAMES:
        raise ValueError(f"unknown fact: {name!r}")
    return get_type_hints(Facts)[name]


@dataclass(frozen=True, slots=True)
class Fact:
    """One thing a listing says. Checked on creation: a wrong type is a ``ValueError``."""

    name: str
    value: Any
    origin: Origin
    quote: str | None = None  # the words that prove it, required for ``TEXT`` and ``WORDS``

    def __post_init__(self) -> None:
        if self.value is None:
            raise ValueError(f"{self.name}: an unknown fact is left out, not stored as None")
        in_a_text = self.origin in (Origin.TEXT, Origin.WORDS)
        if in_a_text and not (self.quote or "").strip():
            raise ValueError(f"{self.name}: a fact read in a text needs its quote")
        object.__setattr__(self, "value", from_plain(fact_type(self.name), self.value))
        if self.name == "price" and self.value <= 0:
            raise ValueError("price: 0 means « on request », a fact to leave out")


def strongest(facts: Iterable[Fact]) -> dict[str, Fact]:
    """The one that speaks for each name: the most trusted, and the last of those."""
    trust = list(Origin)
    best: dict[str, Fact] = {}
    for fact in facts:
        held = best.get(fact.name)
        if held is None or trust.index(fact.origin) <= trust.index(held.origin):
            best[fact.name] = fact
    return best


def merge(facts: Iterable[Fact]) -> Facts:
    """One value per fact. When origins disagree, the most trusted wins."""
    return Facts(**{name: fact.value for name, fact in strongest(facts).items()})


@dataclass(frozen=True, slots=True)
class PricePoint:
    price: int
    seen_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class ListingDraft:
    """A listing as a reader hands it over, before it is stored.

    Addresses end up in a page as links and images: anything but the web is a
    ``ValueError``, so that no listing can bring a ``javascript:`` one.
    """

    source: str  # "safti", "leboncoin", "paste"
    external_id: str  # the site's own identifier, stable when the price changes
    channel: Channel
    url: str | None = None
    title: str = ""
    description: str = ""
    published_at: datetime | None = None
    photos: tuple[str, ...] = ()  # in the site's order. Shown from there, never copied
    facts: tuple[Fact, ...] = ()

    def __post_init__(self) -> None:
        if self.url is not None and not self.url.startswith(("https://", "http://")):
            raise ValueError(f"not a web address: {self.url[:80]!r}")
        for photo in self.photos:
            if not photo.startswith("https://"):
                raise ValueError(f"not the address of a photo: {photo[:80]!r}")

    @property
    def known(self) -> Facts:
        return merge(self.facts)


@dataclass(frozen=True, slots=True, kw_only=True)
class Listing(ListingDraft):
    """A listing once stored."""

    id: int
    property_id: int  # its own property at first; grouping may join several listings
    first_seen_at: datetime
    last_seen_at: datetime
    opened_at: datetime | None = None  # its page was read
    read_at: datetime | None = None  # its description was read by Claude
    withdrawn_at: datetime | None = None
    starting_stock: bool = False  # already online on the first pass: not news
    prices: tuple[PricePoint, ...] = ()  # one per change, oldest first

    @property
    def page_read(self) -> bool:
        """Its page told more than its address.

        False too for a page that is closed to Scout, or that it could not read: ``opened_at``
        is set all the same, for it not to be asked for at every pass.
        """
        beyond = (fact.origin is not Origin.ADDRESS for fact in self.facts)
        return self.opened_at is not None and any(beyond)
