"""IAD, a network of independent agents all over France."""

import re
from dataclasses import replace
from typing import Any

from bs4 import BeautifulSoup

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.french import bare
from scout.core.geo import distance, load_towns
from scout.core.listing import (
    Channel,
    Facts,
    Kind,
    ListingDraft,
    Origin,
    OutdoorSpace,
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Page, says_less
from scout.search.sources.sitemap import SitemapSource
from scout.search.sources.structured import (
    dig,
    dig_list,
    embedded_json,
    json_ld,
    of_type,
    read_html,
)
from scout.search.sources.text import facts, moment, plain, web_addresses

KINDS = {
    "maison": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "immeuble": Kind.BUILDING,
}
# Rooms and area are sometimes missing, and a postcode sometimes precedes the town.
ADDRESS = re.compile(
    rf"https://www\.iadfrance\.fr/annonce/({'|'.join(KINDS)})-vente"
    r"(?:-([0-9]+)-pieces?)?-(?:([0-9]{5})-)?([^/?#]+?)(?:-([0-9]+)m2)?/r([0-9]+(?:-[0-9]+)?)/?"
)

_WRAPPERS = {"Reactive", "ShallowReactive", "Ref", "ShallowRef"}
_FARTHEST = 30  # kilometres between a home and the centre of its town
_SIZE = "?format=auto&width=1170"  # one that its pages ask for: without any, no photo


class Iad(SitemapSource):
    info = SourceInfo(
        key="iad",
        label="IAD",
        home="https://www.iadfrance.fr",
        kinds=frozenset(KINDS.values()),
    )
    lists = tuple(
        f"https://www.iadfrance.fr/sitemap/fr/ads/{kind}.xml"
        for kind in ("house", "apartment", "building", "land")
    )
    numbered = True

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        word, rooms, postcode, town, area, reference = found.groups()
        kind = KINDS[word]
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=kind,
                city=town.replace("-", " "),
                postcode=postcode,
                rooms=rooms,
                living_area=None if kind is Kind.LAND else area,
                land_area=area if kind is Kind.LAND else None,
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:  # the site leads to a list of other listings
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        record = _record(soup, lead.external_id)
        # What the site gives to search engines: less, with a description cut short.
        items = json_ld(soup)
        home = next((item for item in items if "address" in item), None)
        if home is None and not record:
            raise SiteChangedError(CHANGED)
        if not record:
            says_less(self.info, page)
        if record.get("isContractSigned") is True:
            raise SoldError("Ce bien est vendu, ou sous compromis.")

        kind = lead.known.kind
        city = dig(record, "location", "place") or dig(home, "address", "addressLocality")
        postcode = dig(record, "location", "postcode") or dig(home, "address", "postalCode")
        latitude, longitude = _position(dig(record, "location"), city, postcode)
        areas = {dig(one, "type"): dig(one, "value") for one in dig_list(record, "surfaceList")}
        floor_size = dig(home, "floorSize", "value")
        if kind is Kind.LAND:
            living, land = None, areas.get("plot-area") or record.get("mainSurface") or floor_size
        else:
            # A building only has its « surface brute ».
            living = areas.get("living-area") or areas.get("gross-area") or floor_size
            land = areas.get("plot-area")
        features = dig_list(record, "mainFeatures") + dig_list(record, "secondaryFeatures")
        texts = [bare(text) for one in features if isinstance(text := dig(one, "text"), str)]
        return replace(
            lead,
            # « Maison de ville à Nantes (44000) »: the town has its own place.
            title=plain(record.get("title")).partition(" à ")[0],
            # Empty rather than cut.
            description=plain(record.get("description")),
            published_at=moment(record.get("firstPublishDate")),
            photos=web_addresses(
                # The address that the page itself shows them from.
                photo.replace("//images.playiad.com/", "//images.iadfrance.fr/") + _SIZE
                for photo in dig_list(record, "media", "photos")
                if isinstance(photo, str)
            ),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                detached=labels.detached(_typed(features, "joint-ownership-side")[0]),
                city=city,
                postcode=postcode,
                latitude=latitude,
                longitude=longitude,
                price=dig(record, "prices", "formattedMain")
                or dig(of_type(items, "Offer"), "price"),
                condo_fees=dig(record, "coOwnership", "annualFees"),
                living_area=living,
                land_area=land,
                rooms=record.get("roomsCount") or dig(home, "numberOfRooms"),
                # 0 means that there is nothing to say: a building, a plot, a studio.
                bedrooms=record.get("bedroomsCount") or dig(home, "numberOfBedrooms") or None,
                bathrooms=_count(texts, r"salles? (?:de bains?|d eau)"),
                garden=_has(texts, "jardin") or None,
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: _has(texts, "balcons?"),
                        OutdoorSpace.TERRACE: _has(texts, "terrasses?"),
                        OutdoorSpace.LOGGIA: _has(texts, "loggias?"),
                    }
                ),
                pool=_has(texts, "piscine") or None,
                parking_spaces=_count(texts, r"(?:places? de )?(?:parkings?|garages?|box)"),
                storage_rooms=labels.ticked(
                    {
                        StorageRoom.CELLAR: _has(texts, "caves?"),
                        StorageRoom.BASEMENT: _has(texts, "sous sol"),
                        StorageRoom.ATTIC: _has(texts, "combles|greniers?"),
                    }
                ),
                floor=labels.floor(_typed(features, "floors-")[0]),
                lift=_has(texts, "ascenseur") or None,
                energy_class=_class(record, "epc"),
                ghg_class=_class(record, "ges"),
                heating=labels.heating(*_typed(features, "heating")),
                year_built=record.get("constructionYear") or dig(home, "yearBuilt"),
                seller=Seller.PROFESSIONAL,
            ),
        )


def unflatten(values: Any) -> Any:
    """What Nuxt writes in « __NUXT_DATA__ »: a list whose items name each other by their rank.

    The first one is the whole. What leads nowhere, or back to itself, is None, and so
    is a kind of value that Scout has no use for (dates, sets).
    """
    built: dict[int, Any] = {}

    def at(rank: Any) -> Any:
        if type(rank) is not int or not isinstance(values, list) or not 0 <= rank < len(values):
            return None
        if rank not in built:
            built[rank] = None  # for a loop
            built[rank] = build(values[rank])
        return built[rank]

    def build(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: at(rank) for key, rank in value.items()}
        if not isinstance(value, list):
            return value
        if value and isinstance(value[0], str):
            return at(value[1]) if value[0] in _WRAPPERS and len(value) > 1 else None
        return [at(rank) for rank in value]

    return at(0)


def _record(soup: BeautifulSoup, reference: str) -> dict[str, Any]:
    """The listing as the page hands it to its own scripts: fuller, but it may change any day.

    Empty when it isn't there.
    """
    try:
        sent = unflatten(embedded_json(soup, "script#__NUXT_DATA__"))
    except RecursionError:
        return {}
    for query in dig_list(sent, "data", "vue-query-state", "queries"):
        record = dig(query, "state", "data")
        found = _word(dig(record, "propertyListingRef"))
        if found.split("-")[0] == reference.split("-")[0]:
            return record
    return {}


def _word(value: Any) -> str:
    """A text or a number, as a text. Not a list: hold a few that hold each other a few times,
    and the text of the whole no longer fits in this computer."""
    return str(value) if isinstance(value, str | int) else ""


def _typed(features: list[Any], start: str) -> list[Any]:
    """The labels of the features whose type starts so. A single None when there is none."""
    found = [dig(one, "text") for one in features if _word(dig(one, "type")).startswith(start)]
    return found or [None]


def _count(texts: list[str], word: str) -> int | None:
    """How many the features announce: « 2 salles d'eau » is 2, « Parking » is 1. None for none."""
    found = [re.fullmatch(rf"(?:([0-9]{{1,3}}) )?(?:{word})", text) for text in texts]
    return sum(int(match[1] or 1) for match in found if match) or None


def _has(texts: list[str], word: str) -> bool:
    return _count(texts, word) is not None


def _class(record: dict[str, Any], name: str) -> Any:
    """The energy or climate class, when the diagnosis is there."""
    diagnosis = dig(record, "epcGes", name)
    status = _word(dig(diagnosis, "status"))  # « available », « available-excessive »
    return dig(diagnosis, "class") if status.startswith("available") else None


def _position(location: Any, city: Any, postcode: Any) -> tuple[Any, Any]:
    """The coordinates, when they are near the town: the site puts some in another region."""
    latitude, longitude = dig(location, "latitude"), dig(location, "longitude")
    if not all(type(value) in (int, float) for value in (latitude, longitude)):
        return None, None
    if not isinstance(city, str) or not isinstance(postcode, str):
        return None, None
    towns = load_towns().of(Facts(city=city, postcode=postcode))
    near = any(
        distance(latitude, longitude, town.latitude, town.longitude) <= _FARTHEST for town in towns
    )
    return (latitude, longitude) if near else (None, None)
