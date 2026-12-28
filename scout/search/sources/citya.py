"""Citya, a network of property management agencies that also sells.

Its pages of houses and flats carry structured data, those of buildings and plots do
not: everything essential is therefore read from what the page shows.
"""

import re
from dataclasses import replace
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.geo import load_towns
from scout.core.listing import (
    Channel,
    Kind,
    ListingDraft,
    Newness,
    Origin,
    OutdoorSpace,
    Seller,
    StorageRoom,
    Transaction,
    View,
)
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Page
from scout.search.sources.sitemap import SitemapSource
from scout.search.sources.structured import dig, dig_list, json_ld, of_type, one_line, read_html
from scout.search.sources.text import facts, moment, number, plain, web_addresses

HOME = "https://www.citya.com"
KINDS = {
    "maison": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "immeuble": Kind.BUILDING,
}
# An address without a reference at the end lists the homes of a town.
ADDRESS = re.compile(
    rf"https://www\.citya\.com/annonces/vente/({'|'.join(KINDS)})"
    r"/([^/?#]+)-([0-9][0-9abAB][0-9]{3})/([A-Za-z0-9_-]+)/?"
)
_TOWN = re.compile(r"(.*?)\s*\(([0-9][0-9AB][0-9]{3})\)")
# Of a few figures, and from the first: a page may hold a million of them in a row. « T4 120 m² »
# is no home of 4 120 m².
_AREA = r"(?<![\dTF])((?:\d{1,3}(?:\s\d{3}){1,2}|\d{1,7})(?:[.,]\d{1,3})?)\s*m²"
# The other features begin with a number too: « 6 pièces » is not the sixth floor.
_FLOOR = re.compile(r"(?:étage|etage|rdc|rez)\b", re.I)
_LEGAL_NOTICE = "Les informations sur les risques auxquels ce bien est exposé"


class Citya(SitemapSource):
    info = SourceInfo(key="citya", label="Citya", home=HOME, kinds=frozenset(KINDS.values()))
    lists = (f"{HOME}/sitemap.vente.xml",)

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        kind, town, code, reference = found.groups()
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=KINDS[kind],
                **_place(town.replace("-", " "), code),
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:  # the site leads to the list of a town
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        item = of_type(json_ld(soup), "RealEstateListing")  # not for buildings nor plots
        offer = dig(item, "mainEntity")
        status = str(dig(offer, "availability")).rsplit("/", 1)[-1]
        if status in ("SoldOut", "Sold", "OutOfStock", "Discontinued"):
            raise SoldError("Ce bien n'est plus à vendre.")

        heading, town = soup.select_one("h1 .heading-2"), soup.select_one("h1 .ville")
        price = soup.select_one("p.prix")
        features = [one_line(one) for one in soup.select("[data-characteristics-category] li")]
        if heading is None or town is None or price is None or not features:
            raise SiteChangedError(CHANGED)
        for monthly in price.select(".charges"):  # « à partir de … €/mois », for a loan
            monthly.decompose()

        kind, headline = lead.known.kind, one_line(heading)
        area = _first(_AREA, [headline])
        land = _first(rf"^Terrain {_AREA}", features)
        floor = labels.floor(next(filter(_FLOOR.match, features), None))
        floors = number(_first(r"^Im de (\d+) étages?", features))
        # Its « false » and its « 0 » are what nobody filled in: only « true » says something.
        ticked = {
            dig(one, "name")
            for one in dig_list(offer, "itemOffered", "amenityFeature")
            if dig(one, "value") is True
        }
        name = _TOWN.fullmatch(one_line(town))
        place = _place(*name.groups()) if name else {"city": one_line(town)}
        where = soup.select_one("#map")

        return replace(
            lead,
            description=_written(
                _description(soup) or plain(dig(offer, "itemOffered", "description"))
            ),
            published_at=moment(dig(item, "datePosted")),
            photos=_photos(soup),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                **place,
                latitude=where.get("data-latitude") if where else None,
                longitude=where.get("data-longitude") if where else None,
                price=number(one_line(price)) or dig(offer, "price"),
                condo_fees=_first(
                    r"^Quote part dépenses courantes de (.+?€)\s*/\s*an",
                    [one_line(one) for one in soup.find_all("li")],
                ),
                living_area=None if kind is Kind.LAND else area,
                land_area=(area or land) if kind is Kind.LAND else land,
                rooms=_count(features, "pièces?")
                or _first(r"(?<!\d)(\d{1,2}) pièces?", [headline]),
                bedrooms=_count(features, "chambres?"),
                bathrooms=_count(features, "salles? de bains?", "salles? d['’]eau"),
                newness=Newness.NEW
                if _has(features, "(?:maison|appartement|immeuble) neu(?:f|ve)")
                else None,
                detached=labels.detached(_first(r"^(Mitoyen.*)", features))
                if kind is Kind.HOUSE
                else None,
                garden=_has(features, "jardin") or None,
                garden_area=_first(rf"^Jardin {_AREA}", features),
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: "balcony" in ticked or _has(features, "balcons?"),
                        OutdoorSpace.TERRACE: _has(features, "terrasses?"),
                        OutdoorSpace.LOGGIA: _has(features, "loggias?"),
                    }
                ),
                pool="swimmingPool" in ticked or _has(features, "piscine") or None,
                orientations=labels.orientations(_first(r"^Exposition\s*:?\s*(.+)", features)),
                views=labels.ticked({View.OPEN: _has(features, "vue dégagée")}),
                parking_spaces=_count(features, "parkings?", "garages?", "box"),
                storage_rooms=labels.ticked(
                    {
                        StorageRoom.CELLAR: "cellar" in ticked or _has(features, "caves?"),
                        StorageRoom.BASEMENT: _has(features, "sous-sols?"),
                        StorageRoom.ATTIC: _has(features, "greniers?|combles"),
                    }
                ),
                floor=floor,
                top_floor=floor == floors if floor is not None and floors else None,
                lift="elevator" in ticked or "Avec ascenseur" in features or None,
                energy_class=_class(soup, "énergétique"),
                ghg_class=_class(soup, "GES"),
                heating=labels.heating(_first(r"^Chauffage\s*:\s*(.+)", features)),
                year_built=_first(r"^Constru(?:ction|it en) (\d{4})", features),
                seller=Seller.PROFESSIONAL,
            ),
        )


def _place(city: str, code: str) -> dict[str, str]:
    """The number after a town is its postcode, or for large towns its INSEE code."""
    code = code.upper()
    towns = load_towns().named(city, code)
    is_postcode = any(code in town.postcodes for town in towns)
    is_insee = not code.isdigit() or any(code == town.insee for town in towns)
    return {"city": city, "insee" if is_insee and not is_postcode else "postcode": code}


def _first(pattern: str, lines: list[str]) -> str | None:
    """What the pattern captures in the first line where it is found."""
    return next((found[1] for line in lines if (found := re.search(pattern, line))), None)


def _has(features: list[str], words: str) -> bool:
    """Whether a feature names it: « Cave », « 2 caves », « Jardin 200m² »."""
    pattern = re.compile(rf"(?:\d+ )?(?:{words})(?![\w-])", re.I)
    return any(map(pattern.match, features))


def _count(features: list[str], *words: str) -> int | None:
    """« 1 parking » and « 2 garages » make 3. None when no feature counts any."""
    pattern = re.compile(rf"(\d{{1,3}}) (?:{'|'.join(words)})(?![\w-])", re.I)
    return sum(int(found[1]) for found in map(pattern.match, features) if found) or None


def _class(soup: BeautifulSoup, name: str) -> str | None:
    element = soup.select_one(f'[aria-label^="Classe {name} actuelle"]')
    return element["aria-label"].rpartition(":")[2] if element else None


def _description(soup: BeautifulSoup) -> str:
    """The whole text, the part behind « Voir plus » included."""
    element = soup.select_one(".advert-detail-layout__description div.mt-4")
    if element is None:
        return ""
    for button in element.select("summary, button"):
        button.decompose()
    return plain(element.decode_contents())


def _written(text: str) -> str:
    """Nothing, when the agency wrote nothing: « ... », then the notice that the law asks for."""
    own = (line for line in text.splitlines() if not line.startswith(_LEGAL_NOTICE))
    return text if any(map(str.isalnum, "".join(own))) else ""


def _photos(soup: BeautifulSoup) -> tuple[str, ...]:
    """Those of the gallery of this listing, not of the ones that the page suggests."""
    sources = (
        str(image.get("src") or image.get("data-src") or "")
        for image in soup.select(".swiper-caroussel img")
    )
    return web_addresses(urljoin(HOME, source) for source in sources if "/biens/" in source)
