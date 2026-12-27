"""Orpi, a cooperative of estate agencies all over France."""

import re
from dataclasses import replace
from typing import Any

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.listing import (
    Channel,
    Condition,
    Kind,
    ListingDraft,
    Newness,
    Origin,
    OutdoorSpace,
    SaleForm,
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Page
from scout.search.sources.sitemap import SitemapSource
from scout.search.sources.structured import dig, dig_list, embedded_json, read_html
from scout.search.sources.text import facts, moment, plain, web_addresses

KINDS = {
    "maison": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "immeuble": Kind.BUILDING,
}
# Not listed: parking places, and new programmes, whose lots each have an address of their own.
# The end of the town is its postcode, sometimes cut in two, shortened to a department, wrong
# or missing. Addresses abroad that end with a number instead of an identifier are left out.
ADDRESS = re.compile(
    rf"https://www\.orpi\.com/annonce-vente-({'|'.join(KINDS)})(?:-t(\d+))?"
    r"-([^/?#]+?)(?:-(\d\d)-?(\d{3})|-\d+)?"
    r"-([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/?"
)
# Other codes may exist. A new home is told by « new », not by its condition: « new » is also
# the state of an old house that has been done up.
CONDITIONS = {
    "new": Condition.GOOD,
    "mint": Condition.GOOD,
    "good": Condition.GOOD,
    "fair": Condition.TO_REFRESH,
    "poor": Condition.MAJOR_WORKS,
}
# « townhouse » doesn't tell.
WALLS = {"detached": True, "terraced": False, "end_of_terrace": False, "semi_detached": False}


class Orpi(SitemapSource):
    info = SourceInfo(
        key="orpi",
        label="Orpi",
        home="https://www.orpi.com",
        kinds=frozenset(KINDS.values()),
    )
    lists = ("https://www.orpi.com/sitemap-biens-a-vendre.xml",)

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        kind, rooms, town, department, rest, reference = found.groups()
        postcode = department + rest if department else None
        if postcode is None and re.fullmatch(r"\d{5}", town):  # a postcode without its town
            town, postcode = "", town
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=KINDS[kind],
                city=town.replace("-", " "),
                postcode=postcode,
                rooms=rooms if KINDS[kind] in (Kind.HOUSE, Kind.APARTMENT) else None,
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:
            raise PageGoneError(GONE)
        # Everything is in the data that the page hands to its own scripts. The names and
        # contacts of the agents are there too: only the fields named below are read.
        estate = embedded_json(read_html(page.text), "[data-estate]", "data-estate")
        if (
            dig(estate, "reference") != lead.external_id
            or dig(estate, "transaction") != "buy"
            or "price" not in estate
        ):
            raise SiteChangedError(CHANGED)
        if estate.get("sold") is True or estate.get("enabled") is False:
            raise SoldError("Ce bien est vendu, ou retiré de la vente.")

        kind = lead.known.kind
        # A box at « false » is also what an untouched one says: only « true » is kept.
        ticked = {name for name, value in estate.items() if value is True}
        # 0 is what every listing says when nobody filled it in, plots of land included.
        floor, floors = estate.get("storyLocation") or None, estate.get("story")
        shown = "dpeDisplay" in ticked
        heating = [*dig_list(estate, "energyFeatures"), *dig_list(estate, "heatingCoolingFeatures")]
        return replace(
            lead,
            description=plain(estate.get("longAd")),
            published_at=moment(estate.get("onMarketSince")),
            photos=web_addresses(dig_list(estate, "imagesFull")),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                detached=WALLS.get(str(estate.get("subType"))),
                newness=Newness.NEW if "new" in ticked else None,
                condition=None if kind is Kind.LAND else _condition(estate),
                sale_forms=labels.ticked({SaleForm.LIFE_ANNUITY: "isLifeAnnuity" in ticked}),
                city=dig(estate, "city", "name"),
                postcode=estate.get("zipCode"),
                latitude=estate.get("latitude"),
                longitude=estate.get("longitude"),
                price=estate.get("price"),
                # Those of a year, as the page itself says when it shows them.
                condo_fees=estate.get("condoCharge") or None,
                living_area=None if kind is Kind.LAND else estate.get("liveableSurface"),
                # For a flat, the site calls « Terrain » an area that may be anything.
                land_area=None if kind is Kind.APARTMENT else estate.get("lotSurface"),
                rooms=estate.get("nbRooms"),
                bedrooms=estate.get("nbBedrooms"),
                bathrooms=estate.get("nbWashrooms") or None,
                garden="garden" in ticked or None,
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: "balcony" in ticked,
                        OutdoorSpace.TERRACE: "terrace" in ticked,
                    }
                ),
                pool="swimmingPool" in ticked or None,
                orientations=labels.orientations(estate.get("exposure")),
                **labels.parking(estate.get("nbParkingSpaces") or "garage" in ticked),
                storage_rooms=labels.ticked(
                    {
                        StorageRoom.CELLAR: "cellar" in ticked,
                        StorageRoom.ATTIC: "attic" in ticked,
                    }
                ),
                floor=floor,
                top_floor=floor == floors if _is_floor_of(floor, floors) else None,
                lift="elevator" in ticked or None,
                energy_class=_letter(estate.get("consumptionIndex")) if shown else None,
                ghg_class=_letter(estate.get("emissionIndex")) if shown else None,
                heating=labels.heating(*heating),
                seller=Seller.PROFESSIONAL,
            ),
        )


def _condition(estate: Any) -> Condition | None:
    code = estate.get("generalCondition")
    return CONDITIONS.get(code) if isinstance(code, str) else None


def _is_floor_of(floor: Any, floors: Any) -> bool:
    """Whether both are numbers that agree: « story » is the number of floors of the building."""
    return isinstance(floor, int) and isinstance(floors, int) and 0 < floor <= floors


def _letter(rank: Any) -> str | None:
    """The site gives the rank of an energy class: 1 is A, 7 is G."""
    return "ABCDEFG"[rank - 1] if isinstance(rank, int) and 1 <= rank <= 7 else None
