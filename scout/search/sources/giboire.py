"""Giboire, a group of agencies in Rennes, Saint-Malo, Nantes and Angers.

It also builds, lets, and sells offices: its lists hold more of those than of homes for sale.
"""

import re
from dataclasses import replace
from typing import Any

from bs4 import BeautifulSoup

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.french import bare
from scout.core.listing import Channel, Kind, ListingDraft, Newness, Origin, Seller, Transaction
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Page
from scout.search.sources.sitemap import SitemapSource
from scout.search.sources.structured import dig, dig_list, json_ld, read_html
from scout.search.sources.text import facts, number, plain, web_addresses

HOME = "https://www.giboire.com"
KINDS = {"maison": Kind.HOUSE, "appartement": Kind.APARTMENT, "terrain": Kind.LAND}
# The town is there twice, except for a home still to be built: « maison-t5-123456789-a12 ».
ADDRESS = re.compile(
    rf"https://www\.giboire\.com/(?:achat|terrain)/({'|'.join(KINDS)})/([^/?#]+)/"
    r"\1(?:-t([0-9]+))?(?:-\2)?-([^/?#]+)/?"
)
_TO_BE_BUILT = re.compile(r"[0-9]{6,}-")  # the number of its programme, then the one of the lot
_SOLD = {"vendu", "sous compromis", "sous offre"}  # but « Vendu loué » is still for sale
_TOWN = re.compile(r"(.{1,60}?) ?\(([0-9]{5})\)")
_FEES = re.compile(r"^Charges annuelles : ([0-9][0-9 .,]{0,12}) euros", re.M)


class Giboire(SitemapSource):
    info = SourceInfo(key="giboire", label="Giboire", home=HOME, kinds=frozenset(KINDS.values()))
    lists = (f"{HOME}/sitemap_index.xml",)
    mixed = True  # its files are cut every thousand addresses, whatever these are

    def follows(self, url: str) -> bool:
        return "/estate-sitemap" in url

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        name, town, rooms, reference = found.groups()
        kind = KINDS[name]
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=kind,
                newness=Newness.NEW if _TO_BE_BUILT.match(reference) else None,
                city=town.replace("-", " "),
                rooms=_rooms(kind, rooms),
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        # Not the first « RealEstateListing » of the page: that one is the page itself.
        listed = (
            dig(one, "item") for part in json_ld(soup) for one in dig_list(part, "itemListElement")
        )
        item = next((one for one in listed if dig(one, "url") == page.url), None)
        status = str(dig(item, "offers", "availability")).rpartition("/")[2]
        tags = {bare(tag.get_text()) for tag in soup.select(".presentation-bien_tags .tag_label")}
        if tags & _SOLD or status in ("SoldOut", "Sold", "OutOfStock", "Discontinued"):
            raise SoldError("Ce bien est vendu, ou sous compromis.")
        home = dig(item, "offers", "itemOffered")
        if not isinstance(home, dict):
            if not isinstance(item, dict) or "offers" in item:
                raise SiteChangedError(CHANGED)
            home = {}  # a home without a price: the data say nothing of it, and the page does

        kind = lead.known.kind
        more = {dig(one, "name"): dig(one, "value") for one in dig_list(home, "additionalProperty")}
        features = [plain(one.decode_contents()) for one in soup.select(".descriptif-bien_tag")]
        counted = re.findall(r"^([0-9]{1,3}) (.+)$", "\n".join(features), re.M)
        counts = {name: int(count) for count, name in counted}  # « 2 garage(s) »
        area = next((one for one in features if one.endswith(" habitable")), None)
        town = _TOWN.fullmatch(_part(soup, ".presentation-bien_exclu_desc_city"))
        description = _part(soup, ".descriptif-bien_description-text")
        fees = _FEES.search(description)  # the site ends the text with what it knows of them
        slides = soup.select(".popin-slider_slide img")
        return replace(
            lead,
            title=_part(soup, ".descriptif-bien_description-title"),
            description=description or plain(dig(item, "description")),
            photos=web_addresses(slide.get("src") for slide in slides)
            or web_addresses(dig(item, "image")),  # the first five
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                newness=lead.known.newness,
                city=dig(home, "address", "addressLocality") or (town and town[1]),
                postcode=dig(home, "address", "postalCode") or (town and town[2]),
                latitude=dig(home, "geo", "latitude"),
                longitude=dig(home, "geo", "longitude"),
                price=dig(item, "offers", "price"),
                condo_fees=fees[1] if fees else None,
                living_area=dig(home, "floorSize", "value") or number(area),
                land_area=more.get("Superficie") if kind is Kind.LAND else None,
                rooms=_rooms(kind, dig(home, "numberOfRooms", "value") or counts.get("pièce(s)")),
                bedrooms=dig(home, "numberOfBedrooms", "value") or counts.get("chambre(s)"),
                # Left to the text: the bathrooms, since « 1 salle(s) de bains » and « 1 salle(s)
                # d'eau » may be the same room, and the floor (« Nombre d'étage » is about the
                # building).
                parking_spaces=labels.total(
                    counts.get("place(s) de parking"), counts.get("garage(s)")
                ),
                lift="Ascenseur" in features or None,
                energy_class=_part(soup, ".note-dpe-active .description-bien_energy__note"),
                ghg_class=_part(soup, ".note-ges-active .description-bien_energy__note"),
                heating=labels.heating(*(one for one in features if one.startswith("Chauffage"))),
                # On a plot, it is the one of the house to pull down.
                year_built=None if kind is Kind.LAND else more.get("Année de construction"),
                seller=Seller.PROFESSIONAL,
            ),
        )


def _rooms(kind: Kind | None, written: Any) -> float | None:
    """None for a plot, and for a « T1 » house: one to pull down, whose rooms nobody counted."""
    rooms = number(written)
    if rooms is None or kind is Kind.LAND or (kind is Kind.HOUSE and rooms < 2):
        return None
    return rooms


def _part(soup: BeautifulSoup, selector: str) -> str:
    element = soup.select_one(selector)
    return plain(element.decode_contents()) if element else ""
