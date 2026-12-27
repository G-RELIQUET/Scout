"""Expertimo, a network of independent agents all over France."""

import json
import re
from dataclasses import replace
from typing import Any

from bs4 import BeautifulSoup

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.french import bare
from scout.core.listing import (
    Channel,
    Kind,
    ListingDraft,
    Orientation,
    Origin,
    OutdoorSpace,
    SaleForm,
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Page, says_less
from scout.search.sources.sitemap import SitemapSource
from scout.search.sources.structured import dig, dig_list, json_ld, of_type, read_html
from scout.search.sources.text import facts, moment, number, plain, web_addresses

KINDS = {
    "maison": Kind.HOUSE,
    "chateau": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "loft": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "immeuble": Kind.BUILDING,
    "bien": None,  # its page may tell
}
# A few addresses don't say the rooms, the area or the town.
ADDRESS = re.compile(
    rf"https://www\.expertimo\.com/achat-immobilier/annonce/(\d+)-({'|'.join(KINDS)})"
    r"(?:-(\d+)-(pieces?|m2))?(?:-([^/?#]+))?/?"
)
# Only the first one was ever seen. The structured data says « InStock » even then.
SOLD = ("SousCompromis", "SousOffre", "Vendu")
# Shown on its page. « Sous compromis » alone may be about a home that the page suggests.
UNDER_CONTRACT = "Ce bien est sous compromis de vente"
# Days when the site took in its old listings by the thousand: it dates them all from there.
IMPORTS = ("2025-12-03", "2026-10-14")
# From the original of a photo to the copy that the page shows.
PHOTO = re.compile(r"https://expertimo\.staticlbi\.com/\w+/images/([^?#]+)\.\w+")
SHOWN = r"https://photos.immobooster.com/v1/expertimo/\1/1200.webp"
# The page also holds the listing as the agents' software sends it to every French portal: a row
# of 335 cells, in the « Poliris » format. Each one has its place there, counted from 1.
PLACES = {
    "floor": 24,
    "floors": 25,
    "year": 27,
    "south": 35,
    "east": 36,
    "west": 37,
    "north": 38,
    "balconies": 39,
    "lift": 41,
    "cellar": 42,
    "parkings": 43,
    "boxes": 44,
    "terrace": 48,
    "pool": 65,
    "id": 175,
}


class Expertimo(SitemapSource):
    info = SourceInfo(
        key="expertimo",
        label="Expertimo",
        home="https://www.expertimo.com",
        kinds=frozenset(filter(None, KINDS.values())),
    )
    lists = ("https://www.expertimo.com/sitemap.xml?part=annonces-achat",)
    numbered = True

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        reference, word, size, unit, town = found.groups()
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
                city=town.replace("-", " ") if town else None,
                rooms=None if unit == "m2" else size,
                living_area=size if unit == "m2" and kind is Kind.BUILDING else None,
                land_area=size if unit == "m2" and kind is Kind.LAND else None,
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        sent = _sent(soup)
        record = _json(sent, f'{{"annonceId":{lead.external_id},')
        if (
            dig(record, "statut") in SOLD
            or dig(record, "disponible") is False
            or soup.find(string=UNDER_CONTRACT)
        ):
            raise SoldError("Ce bien est vendu, sous compromis, ou retiré de la vente.")
        item = of_type(json_ld(soup), "RealEstateListing")
        home, place = dig(item, "about"), dig(item, "about", "address")
        if not isinstance(place, dict):
            raise SiteChangedError(CHANGED)
        details = dig(record, "details")
        cells = _cells(sent, dig(details, "identifiantTechnique"))
        description = _beside(soup, "Description")  # cut in the structured data
        if not (cells["id"] and description):
            says_less(self.info, page)

        kind = lead.known.kind or KINDS.get(bare(str(dig(details, "typeBien"))).partition(" ")[0])
        area, posted = dig(home, "floorSize", "value"), dig(item, "datePosted")
        # « NON » is also written under a text that praises the pool: only « OUI » is an answer.
        ticked = {name for name, cell in cells.items() if cell == "OUI"}
        energy = dig(details, "bilanConsommationEnergie")
        photos = [PHOTO.sub(SHOWN, str(one)) for one in dig_list(details, "photoUrls")]
        return replace(
            lead,
            title=_beside(soup, "L’annonce en quelques mots") or plain(dig(details, "libelle")),
            description=description,
            published_at=None if str(posted)[:10] in IMPORTS else moment(posted),
            # Search engines are only given the first ten.
            photos=web_addresses(photos if details else dig(item, "image")),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                sale_forms=labels.ticked(
                    {SaleForm.LIFE_ANNUITY: "viager" in bare(str(dig(details, "typeAnnonce")))}
                ),
                city=place.get("addressLocality"),
                postcode=place.get("postalCode"),
                price=None if dig(details, "prixMasque") is True else dig(item, "offers", "price"),
                condo_fees=dig(details, "infos", "chargesAnnuellesCopropriete"),
                living_area=area if kind not in (Kind.LAND, None) else None,
                land_area=dig(details, "surfaceTerrain") or (area if kind is Kind.LAND else None),
                rooms=dig(home, "numberOfRooms") or dig(details, "nombreDePieces"),
                # 0 is what a plot says, and a building whose rooms nobody counted.
                bedrooms=dig(details, "nombreDeChambres") or None,
                bathrooms=labels.total(
                    dig(details, "infos", "nombreDeSallesDeBain"),
                    dig(details, "infos", "nombreDeSallesDEau"),
                ),
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: bool(number(cells["balconies"])),
                        OutdoorSpace.TERRACE: "terrace" in ticked,
                    }
                ),
                pool="pool" in ticked or None,
                orientations=labels.ticked({point: point in ticked for point in Orientation}),
                parking_spaces=sum(number(cells[name]) or 0 for name in ("parkings", "boxes"))
                or None,
                storage_rooms=labels.ticked({StorageRoom.CELLAR: "cellar" in ticked}),
                floor=cells["floor"],
                top_floor=_is_top(number(cells["floor"]), number(cells["floors"])),
                lift="lift" in ticked or None,
                energy_class=energy,
                # Without an energy class, the site has « A » here, and doesn't show it.
                ghg_class=dig(details, "bilanEmissionsGES") if energy in [*"ABCDEFG"] else None,
                heating=labels.heating(_beside(soup, "Chauffage")),
                year_built=cells["year"],
                seller=Seller.PROFESSIONAL,
            ),
        )


def _sent(soup: BeautifulSoup) -> str:
    """What the page hands to its own scripts: pieces of one text, cut anywhere."""
    sent = ""
    for script in soup.find_all("script", string=True):
        _, _, pushed = script.string.partition("self.__next_f.push(")
        piece = dig(_json(pushed, "["), 1)
        sent += piece if isinstance(piece, str) else ""
    return sent


def _json(text: str, start: str) -> Any:
    """The value that starts with these signs. None when there is none, or when it is cut."""
    try:
        return json.JSONDecoder().raw_decode(text, text.index(start))[0]
    except (ValueError, RecursionError):
        return None


def _cells(sent: str, reference: Any) -> dict[str, str]:
    """The row of the listing, by name. All empty when it isn't there, or not where it was."""
    row = _json(sent, '["expertimo",')
    cells = {name: dig(row, place - 1) for name, place in PLACES.items()}
    if cells["id"] != reference:
        cells = dict.fromkeys(PLACES)
    return {name: cell if isinstance(cell, str) else "" for name, cell in cells.items()}


def _beside(soup: BeautifulSoup, label: str) -> str:
    """What the page shows after this label. Empty when it isn't there."""
    found = soup.find(string=label)
    shown = found.parent.find_next_sibling() if found else None
    return plain(shown.decode_contents()) if shown else ""


def _is_top(floor: float | None, floors: float | None) -> bool | None:
    """Some agents count the ground floor among the floors: the last but one may be the top."""
    if floor is None or not floors or floor > floors or floor == floors - 1:
        return None
    return floor == floors
