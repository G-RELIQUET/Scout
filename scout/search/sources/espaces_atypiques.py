"""Espaces Atypiques, a network of agencies that sell lofts, duplexes and houses of character.

Its list keeps for ever the homes it has sold, and the title in an address is written by a
person, who may call a flat « a house in the sky ». Only the page tells what a home is, and
whether it is still for sale.
"""

import re
from collections.abc import Iterable
from dataclasses import replace
from functools import cache
from urllib.parse import unquote

from bs4 import BeautifulSoup, Tag

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.french import bare
from scout.core.geo import load_towns
from scout.core.listing import (
    Channel,
    Condition,
    Kind,
    ListingDraft,
    Origin,
    OutdoorSpace,
    SaleForm,
    Seller,
    Transaction,
)
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Page, says_less
from scout.search.sources.sitemap import SitemapSource
from scout.search.sources.structured import dig, json_ld, of_type, one_line, read_html
from scout.search.sources.text import facts, moment, number, plain, web_addresses

HOME = "https://www.espaces-atypiques.com"
KINDS = {
    "maison": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "immeuble": Kind.BUILDING,
}
SOLD = {"vendu", "sous offre", "sous compromis"}
RENOVATED = {"appartement-renove", "maison-renovee"}  # « à rénover » may be paint or a ruin
AUCTION = re.compile(r"(?:\d+-)?vente-interactive")  # an online auction: the price is the first bid
# The same homes in English (« /en/for-sale/ ») and professional premises (« /pro/ventes/ »)
# are in the same files.
ADDRESS = re.compile(rf"{re.escape(HOME)}/ventes/([^/?#-]+-[^/?#]+)/?")


class EspacesAtypiques(SitemapSource):
    info = SourceInfo(
        key="espaces_atypiques",
        label="Espaces Atypiques",
        home=HOME,
        kinds=frozenset(KINDS.values()),
    )
    lists = (f"{HOME}/sitemap_index.xml",)

    def follows(self, url: str) -> bool:
        return re.fullmatch(rf"{re.escape(HOME)}/vente-sitemap\d*\.xml", url) is not None

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        # The whole of it: two agencies give the same number, and even one of them twice.
        reference = unquote(found[1])
        postcode, _, title = reference.partition("-")
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                city=_town(title, postcode),
                postcode=postcode,  # none in the oldest addresses
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        article = soup.select_one("article.type-vente")
        if article is None:
            raise SiteChangedError(CHANGED)
        told = [one_line(one) for one in soup.select(".infos-cles .info-cle, #infos-plus li")]
        price = _first(r"Prix de vente (\d.*)", told)

        # « Sous offre » is shown beside the town and « Vendu » in place of the price. The site
        # also files the listing so; when it only does that, and still shows a price, the home
        # is kept: a doubt is no proof. Nor is the menu, where every page has « Biens vendus ».
        shown, status = soup.select("#infos-resume span"), _terms(article, "statut-offre-")
        if not status:
            says_less(self.info, page)
        if _is_sold(map(one_line, shown)) or (_is_sold(status) and not price):
            raise SoldError("Ce bien est vendu, ou sur le point de l'être.")

        area = _first(r"Surface (\d.*)", told)
        land = _first(r"Terrain (\d.*)", told)
        if not (price or area or land):
            raise SiteChangedError(CHANGED)

        kinds, tags = _terms(article, "type-de-bien-"), _terms(article, "hashtag-")
        kind = next((KINDS[name] for name in KINDS if name in kinds), None)
        # A building of offices is one too. The others are « usage-residentiel ».
        if kind in (None, Kind.BUILDING) and "usage-professionnel" in article["class"]:
            kind = Kind.OTHER
        # A house has one too: how high it goes.
        is_flat = kind is Kind.APARTMENT
        floor = labels.floor(_first(r"Étage : (.+)", told)) if is_flat else None
        floors = number(_first(r"(\d{1,2}) étages? dans l['’]immeuble", told))
        is_auction = any(map(AUCTION.fullmatch, tags))
        item = of_type(json_ld(soup), "RealEstateListing")
        where = dig(item, "mainEntity", "geo")
        text = soup.select_one("#annonce-description")

        return replace(
            lead,
            title=one_line(soup.select_one("h1.annonce-title")),
            description=plain(text.decode_contents() if text else dig(item, "description")),
            published_at=moment(dig(item, "datePosted")),
            photos=web_addresses(one.get("href") for one in soup.select("#gallery a.rsImg")),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                condition=Condition.RENOVATED if tags & RENOVATED else None,
                sale_forms=labels.ticked(
                    {
                        SaleForm.TENANTED: "Bail en cours : Oui" in told,
                        SaleForm.AUCTION: is_auction,
                    }
                ),
                city=_first(r"(.+) \d{5}$", told),
                postcode=_first(r".+ (\d{5})$", told),
                latitude=dig(where, "latitude"),
                longitude=dig(where, "longitude"),
                price=None if is_auction else price,
                condo_fees=_first(r"Charges annuelles : (.+)", told),
                living_area=None if kind is Kind.LAND else area,
                land_area=land or (area if kind is Kind.LAND else None),
                rooms=_first(r"(\d{1,3}) pièces?$", told),
                bedrooms=_first(r"(\d{1,3}) chambres?$", told),
                bathrooms=_first(r"Salles? de bain/eau (\d{1,3})$", told),
                garden="maison-avec-jardin" in tags or None,
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: "appartement-avec-balcon" in tags,
                        OutdoorSpace.TERRACE: "appartement-terrasse" in tags,
                    }
                ),
                pool="maison-avec-piscine" in tags or None,
                parking_spaces=_first(r"Stationnement : (\d{1,3}) places?$", told),
                floor=floor,
                # Never a « no »: a duplex on the second floor of three may reach the roof.
                top_floor="appartement-dernier-etage" in tags
                or (floor and floor == floors)
                or None,
                energy_class=_letter(soup, "cep"),
                ghg_class=_letter(soup, "eges"),
                seller=Seller.PROFESSIONAL,
            ),
        )


def _town(title: str, postcode: str) -> str | None:
    """« gennes val de loire », from « gennes-val-de-loire-belle-longere-1234 ».

    Nothing parts a town from the title that follows: it is the longest run of words that
    is a town of this postcode.
    """
    words, towns = bare(title).split()[:8], _towns(postcode)  # no name has more words
    for count in range(len(words), 0, -1):
        if "".join(words[:count]) in towns:
            return " ".join(words[:count])
    return None


@cache
def _towns(postcode: str) -> frozenset[str]:
    """The towns of a postcode as one word each, « lisleadam »: addresses lose apostrophes."""
    towns = load_towns()
    codes = towns.reachable([town.insee for town in towns.named("", postcode)])
    return frozenset(
        bare(town.name).replace(" ", "") for town in filter(None, map(towns.get, codes))
    )


def _is_sold(words: Iterable[str]) -> bool:
    return not SOLD.isdisjoint(map(bare, words))


def _terms(article: Tag, family: str) -> set[str]:
    """How the site files this listing: « type-de-bien-maison », « hashtag-longere »."""
    return {name.removeprefix(family) for name in article["class"] if name.startswith(family)}


def _first(pattern: str, lines: list[str]) -> str | None:
    """What the pattern captures in the first line that begins so."""
    return next((found[1] for line in lines if (found := re.match(pattern, line))), None)


def _letter(soup: BeautifulSoup, scale: str) -> str | None:
    active = soup.select_one(f"#{scale} li.active")
    return str(active.get("id")).removeprefix(f"{scale}-") if active else None
