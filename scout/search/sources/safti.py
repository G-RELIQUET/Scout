"""Safti, a network of independent agents all over France. The model for the other sources."""

import json
import re
from dataclasses import replace
from typing import Any

from bs4 import BeautifulSoup

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.listing import (
    Channel,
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
from scout.search.sources.structured import dig, dig_list, json_ld, of_type, read_html
from scout.search.sources.text import facts, moment, plain, web_addresses

KINDS = {
    "maison": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "immeuble": Kind.BUILDING,
}
ADDRESS = re.compile(
    rf"https://www\.safti\.fr/annonces/achat/({'|'.join(KINDS)})/([^/?#]+)-(\d{{5}})/(\d+)/?"
)


class Safti(SitemapSource):
    info = SourceInfo(
        key="safti",
        label="Safti",
        home="https://www.safti.fr",
        kinds=frozenset(KINDS.values()),
    )
    lists = tuple(
        f"https://www.safti.fr/sitemaps/sitemap.annonce.{kind}.disponible.xml" for kind in KINDS
    )
    numbered = True

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        kind, town, postcode, reference = found.groups()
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
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:  # the site leads to « /bien-indisponible »
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        item = of_type(json_ld(soup), "RealEstateListing")
        if item is None:
            raise SiteChangedError(CHANGED)
        record = _record(soup, lead.external_id)
        if not record:
            says_less(self.info, page)
        if record.get("sold") is True or record.get("underCompromise") is True:
            raise SoldError("Ce bien est vendu, ou sous compromis.")

        # The essential comes from what the site gives to search engines, and won't change soon.
        home, kind = dig(item, "mainEntity"), lead.known.kind
        more = {dig(one, "name"): dig(one, "value") for one in dig_list(home, "additionalProperty")}
        has = [
            *dig_list(record, "amenagements", "Commodités"),
            *dig_list(record, "amenagements", "Aménagements extérieurs"),
        ]
        floor, floors = record.get("floor"), record.get("floorNumber")
        return replace(
            lead,
            title=_part(soup, "text-accroche-annonce") or plain(dig(item, "name")),
            # Whole, when the structured data cuts it after 300 characters.
            description=_part(soup, "corps-description") or plain(dig(item, "description")),
            published_at=moment(dig(item, "datePosted")),
            photos=web_addresses(dig(item, "image")),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                city=dig(home, "address", "addressLocality"),
                postcode=dig(home, "address", "postalCode"),
                latitude=record.get("lat"),
                longitude=record.get("lng"),
                price=dig(item, "offers", "price"),
                condo_fees=record.get("condominiumFees"),
                # For a plot, the site repeats the area of the land here.
                living_area=None if kind is Kind.LAND else dig(home, "floorSize", "value"),
                land_area=more.get("Surface du terrain"),
                rooms=dig(home, "numberOfRooms"),
                bedrooms=dig(home, "numberOfBedrooms"),
                bathrooms=labels.total(
                    record.get("bathroomNumber"), record.get("showerRoomNumber")
                ),
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: "Balcon" in has,
                        OutdoorSpace.TERRACE: "Terrasse" in has,
                        OutdoorSpace.LOGGIA: "Loggia" in has,
                    }
                ),
                pool="Piscine" in has or None,
                orientations=labels.orientations(*dig_list(record, "amenagements", "Exposition")),
                # Sometimes « Box » is ticked, and the number left at 0.
                parking_spaces=more.get("Stationnements")
                or len(dig_list(record, "amenagements", "Stationnement"))
                or None,
                storage_rooms=labels.ticked(
                    {
                        StorageRoom.CELLAR: "Cave" in has,
                        StorageRoom.BASEMENT: "Sous-sol" in has,
                        StorageRoom.ATTIC: "Présence de combles" in has,
                    }
                ),
                floor=floor,
                top_floor=floor == floors if floor is not None and floors else None,
                lift="Ascenseur" in has or None,
                energy_class=more.get("Classe énergie (DPE)"),
                ghg_class=more.get("Classe climat (GES)"),
                heating=labels.heating(more.get("Chauffage")),
                year_built=dig(home, "yearBuilt"),
                seller=Seller.PROFESSIONAL,
            ),
        )


def _record(soup: BeautifulSoup, reference: str) -> dict[str, Any]:
    """The listing as the page hands it to its own scripts: fuller, but it may change any day.

    Empty when it isn't there: what it alone says is then « non précisé ».
    """
    read, sent = json.JSONDecoder().raw_decode, ""
    try:
        for script in soup.find_all("script", string=True):
            _, _, pushed = script.string.partition("self.__next_f.push(")
            piece = dig(read(pushed)[0], 1) if pushed else None
            sent += piece if isinstance(piece, str) else ""
        record = read(sent.partition('"annonce":')[2])[0]
    except ValueError:
        return {}
    return record if str(dig(record, "propertyReference")) == reference else {}


def _part(soup: BeautifulSoup, name: str) -> str:
    """The text of an element that the site names for its own tests. Empty when it isn't there.

    The description is there twice, for the printer then for the screen: taken once.
    """
    element = soup.select_one(f'[data-testid="{name}"]')
    if element is None:
        return ""
    parts = [plain(part.decode_contents()) for part in element.find_all(recursive=False)]
    if len(parts) > 1 and parts[0] and parts[0] in parts[1]:
        return parts[0]
    return plain(element.decode_contents())
