"""Cimm, a network of agencies.

An address holds a number and a title, never a town: the search of the site says what is for
sale around one. Nothing is structured, so everything is read from what the pages show. The
agencies use two different programs, and some facts are only written the way of one of them.
"""

import asyncio
import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.french import bare
from scout.core.geo import Towns
from scout.core.listing import (
    Channel,
    Kind,
    ListingDraft,
    Origin,
    SaleForm,
    Seller,
    Transaction,
)
from scout.core.mentions import OUTRIGHT
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Fetch, Page, Target
from scout.search.sources.city_page import Results, TownPage, fewest, towns_to_ask
from scout.search.sources.sitemap import read_sitemap
from scout.search.sources.structured import one_line, read_html
from scout.search.sources.text import facts, number, plain, web_addresses

HOME = "https://cimm.com"
ADDRESS = re.compile(rf"{re.escape(HOME)}/bien/([^/?#]*)-p(\d+)")
SEARCHES = {
    Kind.HOUSE: "maison",  # villas, farms, chalets and castles are among them
    Kind.APARTMENT: "appartement",
    Kind.LAND: "terrain",
    Kind.BUILDING: "immeuble",
}
_NAMES = {
    Kind.HOUSE: "maison propriete",
    Kind.APARTMENT: "appartement",
    Kind.LAND: "terrain",
    Kind.BUILDING: "immeuble",
    Kind.OTHER: "bureau cave commerce garage local locaux parking",
}
KINDS = {name: kind for kind, names in _NAMES.items() for name in names.split()}
OPERATIONS = {
    "vente": Transaction.SALE,
    "viager": Transaction.SALE,
    "location": Transaction.RENT,
}
# A search shows what is up to 15 km north, south, east and west of the centre of its town.
# A home may be shown 7 km away from the centre of its own.
_REACH = 15 - 7
# One of the two programs titles by itself: « À vendre - Maison ancienne, 5 pièces située à … ».
_MADE_UP = re.compile(r"À (?:vendre|louer) - (.{1,200}) située?s? à (.{1,80}) \((\d{5})\)")
_SOLD = re.compile(r"vendue?|sous[ -](?:compromis|offre)(?: de vente)?", re.I)


class Cimm:
    info = SourceInfo(key="cimm", label="Cimm", home=HOME, kinds=frozenset(SEARCHES))
    landmark = f"{HOME}/search/achat/maison/grenoble-38000"  # where the network was born

    async def online(self, fetch: Fetch) -> frozenset[str]:
        """Rentals and shops included: the list doesn't tell them apart."""
        body = await fetch.file(f"{HOME}/sitemap.xml")
        listed = await asyncio.to_thread(read_sitemap, body)
        found = frozenset(one[2] for one in map(ADDRESS.fullmatch, listed.addresses) if one)
        if not found:
            raise SiteChangedError(CHANGED)
        return found

    def town_pages(self, target: Target) -> Sequence[TownPage]:
        """One search for all that is looked for, every few towns.

        A single kind has its own search. For two of them, one search of all that is for sale
        takes a quarter fewer pages than two apart: around most towns, it fits on one page.
        """
        wanted = {kind: towns_to_ask(target, kind) for kind in SEARCHES}
        kinds = [kind for kind, towns in wanted.items() if towns]
        search = SEARCHES[kinds[0]] if len(kinds) == 1 else "bien"
        # The site knows no district and no former town, only the whole.
        wholes = {
            whole.insee: whole
            for towns in wanted.values()
            for whole in (target.towns.get(town.part_of or "") or town for town in towns)
            if whole.postcodes
        }
        largest_first = sorted(wholes.values(), key=lambda town: (-town.population, town.insee))
        return [
            TownPage(
                f"{search} {town.insee}",
                (
                    f"{HOME}/search/achat/{search}"
                    f"/{bare(town.name).replace(' ', '-')}-{town.postcodes[0]}",
                ),
            )
            for town in fewest(largest_first, _REACH)
        ]

    def read_results(self, page: Page, towns: Towns) -> Results:
        """Shops and offices included, as the total counts them: nobody looks for ``OTHER``."""
        soup = read_html(page.text)
        town = soup.select_one('input[name="citycode"]')
        if town is None:
            raise SiteChangedError(CHANGED)
        if not town.get("value"):  # one that the site doesn't know: it shows the whole country
            raise PageGoneError(GONE)
        total = number(one_line(soup.select_one(".header-results p")))
        if total is None:
            raise SiteChangedError(CHANGED)
        cards = soup.select("#js-realties-list .realty-card[href]")
        following = soup.select_one("#js-pagination-container .next a[href]")
        return Results(
            leads=tuple(lead for card in cards if (lead := self._read_card(card))),
            following=urljoin(page.url, str(following["href"])) if following else None,
            total=int(total),
        )

    def _read_card(self, card: Tag) -> ListingDraft | None:
        lead = self.read_address(str(card["href"]))
        told = _in_short(_lines(card, ".detail"))
        if lead is None or told["transaction"] is Transaction.RENT:
            return None
        postcode, _, city = one_line(card.select_one(".address")).rpartition(", ")
        found = facts(
            Origin.ADDRESS,
            **told,
            city=city,
            postcode=postcode,
            price=one_line(card.select_one(".price")),
            bedrooms=_bedrooms(card),
        )
        return replace(lead, facts=(*lead.facts, *found))

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        # A person wrote this title. Never « vendu »: some of these homes are still for sale.
        words = found[1].replace("-", " ")
        return ListingDraft(
            source=self.info.key,
            external_id=found[2],
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                sale_forms=labels.ticked(
                    {form: bool(said.search(words)) for form, said in OUTRIGHT.items()}
                ),
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:  # the site leads to something else
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        for others in soup.select(".similar-realties"):
            others.decompose()
        if any(map(_SOLD.fullmatch, soup.stripped_strings)):
            raise SoldError("Ce bien est vendu, ou sous compromis.")
        title = one_line(soup.title).rpartition(" | ")[0]
        made_up = _MADE_UP.fullmatch(title)
        sort, city, postcode = made_up.groups() if made_up else ("", _city(soup), None)
        # The area of some plots is in the title alone.
        told = _in_short([*_lines(soup, "h1 span"), sort])
        if told["transaction"] is None:
            raise SiteChangedError(CHANGED)

        is_rent = told["transaction"] is Transaction.RENT
        fees = dict(line.partition(" : ")[::2] for line in _lines(soup, ".reponsible_fees"))
        has = set(_lines(soup, ".equipments p"))
        text = soup.select_one(".description-text")
        where = soup.select_one("#property-map-container")
        return replace(
            lead,
            # « Bien » is what the site writes for whoever gave no title to the other program.
            title="" if made_up or bare(title) == "bien" else title,
            description=plain(text.decode_contents()) if text else "",
            photos=web_addresses(image.get("src") for image in soup.select("#gallery-track img")),
            facts=facts(
                Origin.FIELD,
                **told,
                detached=labels.detached(sort),
                city=city,
                postcode=postcode,
                latitude=where.get("data-lat") if where else None,
                longitude=where.get("data-lng") if where else None,
                # Agency fees included, those that the buyer pays too.
                price=None if is_rent else one_line(soup.select_one(".price")),
                condo_fees=fees.get("Charges annuelles"),
                bedrooms=_bedrooms(soup),
                single_level="plain pied" in bare(sort) or None,
                pool="Piscine" in has or None,
                lift="Ascenseur" in has or None,
                energy_class=_letter(soup, "dpe", "énergie"),
                ghg_class=_letter(soup, "ges", "climat"),
                seller=Seller.PROFESSIONAL,
            ),
        )


def _in_short(told: list[str]) -> dict[str, Any]:
    """« Vente », « Maison », « 6 pièces », « 125 m² »: how a card and a page both begin."""
    words = [word for label in told for word in bare(label).split()]
    kind = next((KINDS[word] for word in words if word in KINDS), None)
    area = next((label for label in told if label.endswith("m²")), None)
    rooms = next((label for label in told if "pièce" in label), None)
    is_land = kind is Kind.LAND  # « Surface habitable », « 1 pièce »: said of a plot too
    return {
        "transaction": next((OPERATIONS[word] for word in words if word in OPERATIONS), None),
        "sale_forms": frozenset({SaleForm.LIFE_ANNUITY}) if "viager" in words else None,
        "kind": kind,
        "living_area": None if is_land else area,
        "land_area": area if is_land else None,
        "rooms": None if is_land else rooms,
    }


def _bedrooms(listing: Tag) -> str:
    return one_line(listing.select_one(".equipments p:has(.fa-bed)"))


def _city(soup: BeautifulSoup) -> str | None:
    """« Photo principale - Maison à Nantes »: many pages write the town nowhere else."""
    photo = soup.select_one(".main-photo img[alt]")
    return str(photo["alt"]).partition(" à ")[2] if photo else None


def _letter(soup: BeautifulSoup, scale: str, name: str) -> str | None:
    """The one that is lit on the scale, or else, when that is a picture, the one written below."""
    lit = soup.select_one(f".{scale}-col .active .diag-bar")
    said = re.search(rf"Classe {name} ([A-G])\b", one_line(soup.select_one(".legal-addon-text")))
    return one_line(lit) or (said[1] if said else None)


def _lines(listing: Tag, selector: str) -> list[str]:
    return [one_line(one) for one in listing.select(selector)]
