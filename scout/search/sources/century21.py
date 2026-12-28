"""Century 21, a network of agencies.

The address of a listing there is a number, which says nothing: homes are found in the results of
each town. No page carries structured data: everything is read from what they show.
"""

import asyncio
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import replace
from functools import cache
from itertools import pairwise
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.french import bare
from scout.core.geo import Town, Towns, load_towns
from scout.core.listing import (
    Channel,
    Kind,
    ListingDraft,
    Origin,
    OutdoorSpace,
    Seller,
    StorageRoom,
    Transaction,
    View,
)
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Fetch, Page, Target
from scout.search.sources.city_page import Results, TownPage, towns_to_ask
from scout.search.sources.sitemap import read_sitemap
from scout.search.sources.structured import read_html
from scout.search.sources.text import facts, number, plain, web_addresses

HOME = "https://www.century21.fr"
KINDS = {
    "maison": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "immeuble": Kind.BUILDING,
}
ADDRESS = re.compile(rf"{re.escape(HOME)}/trouver_logement/detail/(\d+)/?")
SEARCH = re.compile(
    rf"{re.escape(HOME)}/annonces/achat-(?:{'|'.join(KINDS)})/(?:v|cpv)-[^/?#]+/(?:page-\d+/)?"
)
# This site goes on using former names that « communes.csv » doesn't hold: a town was renamed, or
# merged with its neighbours. Only those of the towns of more than 5 000 people.
_FORMER = {
    "06114": "st+andre",
    "12133": "luc",
    "30243": "st+christol+les+ales",
    "35176": "guipry messac",
    "40197": "morcenx",
    "44003": "ancenis st+gereon",
    "44055": "la+baule",
    "44066": "grandchamps+des+fontaines",
    "50099": "carentan",
    "56251": "theix noyalo",
    "59586": "templeuve",
    "62757": "st+martin+au+laert tatinghem",
    "63103": "chatelguyon",
    "69096": "grigny",
    "74112": "epagny metz+tessy",
    "74123": "faverges seythenex",
    "76484": "oissel",
    "78401": "meulan",
    "81271": "st+sulpice",
    "85152": "la+chapelle+achard la+mothe+achard",
    "85194": "chateau+d+olonne olonne+sur+mer",
    "88413": "st+die",
    "91228": "courcouronnes evry",
    "91577": "stry+sur+seine",
    "93070": "st+ouen",
}
_SAINTS = {"saint": "st", "sainte": "ste", "saints": "sts", "saintes": "stes"}

_PLACE = re.compile(r"(.+?)(?: -)? (\d[\dAB]\d{0,3})")
_AREA = re.compile(r"(\d[\d .,]{0,12}) ?m2")
_ROOMS = re.compile(r"(\d{1,3}) pièce")
_POSTCODE = re.compile(r"\((\d{5})\)")
_SPACES = re.compile(r"(\d{1,3}) place\(s\)")
_SOLD = re.compile(r"vendue?|sous (?:compromis|offre)")

_FILL = re.compile(r"fill:(#[0-9a-f]{3,6})")
_EDGE = "#1d1d1b"
_ENERGY = "#00a06d", "#52b153", "#a5cc74", "#f4e70f", "#f0b40f", "#eb8235", "#d7221f"
_CLIMATE = "#a4dbf8", "#8cb4d3", "#7792b1", "#606f8f", "#4d5271", "#393551", "#281b35"
_CLASSES = dict(zip(_ENERGY + _CLIMATE, "ABCDEFG" * 2, strict=True))


class Century21:
    info = SourceInfo(
        key="century21", label="Century 21", home=HOME, kinds=frozenset(KINDS.values())
    )
    landmark = f"{HOME}/annonces/achat-appartement/v-lyon/"

    async def online(self, fetch: Fetch) -> frozenset[str]:
        file = await fetch.file(f"{HOME}/sitemap-vente_detail.xml")
        return await asyncio.to_thread(_numbers, file)

    def town_pages(self, target: Target) -> list[TownPage]:
        asked = [
            (town.population, word, places)
            for word, kind in KINDS.items()
            for town in towns_to_ask(target, kind)
            for places in _searches(town, target.towns)
        ]
        asked.sort(key=lambda one: one[0], reverse=True)
        return [
            TownPage(
                f"{word} {places[0]}",
                tuple(f"{HOME}/annonces/achat-{word}/{place}/" for place in places),
            )
            for _, word, places in asked
        ]

    def read_results(self, page: Page, towns: Towns) -> Results:
        if SEARCH.fullmatch(page.url) is None:
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        cards = soup.select(".js-the-list-of-properties-list-property [data-uid]")
        if not cards and soup.select_one(".js-the-list-of-properties-no-results") is None:
            raise SiteChangedError(CHANGED)
        total = number(_text(soup.select_one(".js-the-list-of-properties-number-of-results h2")))
        following = soup.select_one('.js-the-pagination-bar a[aria-label="next"]')
        return Results(
            leads=tuple(self._card(card, towns) for card in cards),
            following=urljoin(page.url, str(following["href"])) if following else None,
            total=None if total is None else int(total),
        )

    def _card(self, card: Tag, towns: Towns) -> ListingDraft:
        label, heading, price = (
            _text(card.select_one(f".c-text-theme-heading-{level}")) for level in (3, 4, 1)
        )
        place, _, size = heading.partition("\n")
        kind = _kind(label)
        return replace(
            self._draft(str(card["data-uid"])),
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=kind,
                **_place(place, towns),
                price=price,
                rooms=_first(_ROOMS, size),
                **{"land_area" if kind is Kind.LAND else "living_area": _first(_AREA, size)},
            ),
        )

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        return self._draft(found[1]) if found else None

    def _draft(self, reference: str) -> ListingDraft:
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            url=f"{HOME}/trouver_logement/detail/{reference}/",
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        banner = _text(soup.select_one(".c-the-detail-images__banner"))  # « Exclusivité »
        if any(_SOLD.fullmatch(bare(line)) for line in banner.splitlines()):
            raise SoldError("Ce bien est vendu, ou sous compromis.")
        heading = [_text(line) for line in soup.select(".c-the-property-abstract h1 > span")]
        price = soup.select_one(".c-the-property-abstract__price")
        if len(heading) < 2 or price is None:
            raise SiteChangedError(CHANGED)

        label, size, place = heading[0], " ".join(heading[1:-1]), heading[-1]
        kind, area = _kind(label), _first(_AREA, size)
        postcode = _first(
            _POSTCODE, _text(soup.select_one(".c-the-breadcrumb-trail li:last-of-type"))
        )
        said = _said(soup)
        has = {name.removeprefix("surface ") for name in said}  # « Surface balcon : 8 m2 »
        listed = [
            _text(room) for room in soup.select(".c-the-property-detail-global-view__list li li")
        ]
        rooms = listed if _is_all_of_it(listed, area) else []
        return replace(
            lead,
            description=_text(
                soup.select_one(".c-the-property-detail-description .has-formated-text")
            ),
            photos=web_addresses(
                urljoin(HOME, str(slide["data-src"]))
                for slide in soup.select(".js-the-detail-images-slides-item[data-src]")
            ),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.RENT if "à louer" in label else Transaction.SALE,
                kind=kind,
                **_place(place, load_towns(), postcode),
                price=_text(price),
                condo_fees=number(said.get("charges courantes par an"))
                or 12 * (number(said.get("charges mois")) or 0),
                living_area=None if kind is Kind.LAND else area,
                land_area=said.get("surface terrain") or (area if kind is Kind.LAND else None),
                rooms=_first(_ROOMS, size),
                bedrooms=_count("chambre|suite", rooms),
                bathrooms=_count("salles? d(?:e bain|e douche| eau)", rooms),
                single_level="plain pied" in has or None,
                garden=bool(has & {"jardin", "jardin et cour"}) or None,
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: "balcon" in has,
                        OutdoorSpace.TERRACE: "terrasse" in has,
                        OutdoorSpace.LOGGIA: "loggia" in has,
                    }
                ),
                pool="piscine" in has or None,
                views=labels.ticked(
                    {View.OPEN: "degagee" in has, View.NOT_OVERLOOKED: "sans vis a vis" in has}
                ),
                **_parking(said, listed),
                storage_rooms=labels.ticked(
                    {
                        StorageRoom.CELLAR: "cave" in has or _is_among("cave", listed),
                        StorageRoom.BASEMENT: "sous sol" in has or _is_among("sous sol", listed),
                        StorageRoom.ATTIC: "grenier" in has or _is_among("grenier", listed),
                    }
                ),
                floor=labels.floor(said.get("etage")),
                lift="ascenseur" in has or None,
                energy_class=_class(soup, "dpe"),
                ghg_class=_class(soup, "ges"),
                heating=labels.heating(said.get("chauffage")),
                year_built=said.get("annee construction"),
                seller=Seller.PROFESSIONAL,
            ),
        )


def _numbers(file: bytes) -> frozenset[str]:
    found = map(ADDRESS.fullmatch, read_sitemap(file).addresses)
    numbers = frozenset(address[1] for address in found if address)
    if not numbers:
        raise SiteChangedError(CHANGED)
    return numbers


# --- Towns ----------------------------------------------------------------------


def _slug(name: str) -> str:
    """« L'Isle-Adam » is « l+isle+adam », « Saint-Malo » is « st+malo ». Saintes stays as it is."""
    words = bare(name).split()
    return "+".join(words if len(words) == 1 else [_SAINTS.get(word, word) for word in words])


@cache
def _names(towns: Towns) -> dict[str, list[str]]:
    """What the site calls each town: its name, and the former ones, which keep their results."""
    names = defaultdict(dict, {code: dict.fromkeys(old.split()) for code, old in _FORMER.items()})
    for name in sorted(towns.names):
        slug = _slug(name)
        for town in towns.named(name):
            if town.is_place:
                continue
            now = _slug(town.name)
            # Larivière answers to « La Rivière » too, which is another town.
            if now == slug or now.replace("+", "") != slug.replace("+", ""):
                names[town.insee][slug] = None
    return {code: list(slugs) for code, slugs in names.items()}


@cache
def _called(towns: Towns) -> dict[str, list[Town]]:
    """The towns that have such a name, the most populated first."""
    called = defaultdict(list)
    for code, names in _names(towns).items():
        if town := towns.get(code):
            for name in names:
                called[name].append(town)
    for held in called.values():
        held.sort(key=lambda town: -town.population)
    return called


def _searches(town: Town, towns: Towns) -> Iterator[list[str]]:
    """The searches that show all of a town, each with the addresses it may have.

    « v-nantes » for the only town of that name, « cpv-44600_st+nazaire » for one of several: the
    site knows one or the other. The second only shows the homes that have this postcode.
    """
    whole = towns.get(town.part_of) if town.part_of else None
    codes = town.postcodes or (whole or town).postcodes
    if whole and town.postcodes:  # a district, and never the city that holds it
        yield from ([f"cpv-{code}_{_slug(whole.name)}"] for code in codes)
        return
    for name in _names(towns).get(town.insee, ()):
        by_code, homonyms = [f"cpv-{code}_{name}" for code in codes], _called(towns)[name]
        if len(homonyms) == 1:
            yield [f"v-{name}", *by_code]
            continue
        for place in by_code:
            is_likely = town is homonyms[0] and place is by_code[0]  # to be the only one it knows
            yield [place, f"v-{name}"] if is_likely else [place]


def _place(text: str, towns: Towns, postcode: str | None = None) -> dict[str, str | None]:
    """« ST HERBLAIN 44 », « PARIS 75011 »: the department tells apart two towns of one name."""
    found = _PLACE.fullmatch(text)
    name, code = found.groups() if found else (text, "")
    code = postcode or code
    there = [
        town.insee
        for town in _called(towns).get(_slug(name), ())
        if any(one.startswith(code) for one in (town.insee, *town.postcodes))
    ]
    return {"city": name, "postcode": code, "insee": there[0] if len(there) == 1 else None}


# --- What a page shows ----------------------------------------------------------


def _text(element: Tag | None) -> str:
    return plain(element.decode_contents()) if element else ""


def _first(pattern: re.Pattern[str], text: str) -> str | None:
    found = pattern.search(text)
    return found[1] if found else None


def _kind(label: str) -> Kind | None:
    """« Appartement F3 à vendre »."""
    return KINDS.get(bare(label).partition(" ")[0])


def _said(soup: BeautifulSoup) -> dict[str, str]:
    """« Garage : 1 place(s) » by name, and « Double vitrage, plain pied » one name at a time."""
    said: dict[str, str] = {}
    for line in soup.select(
        ".c-the-property-detail-global-view__list > li, .c-the-property-detail-equipment p,"
        " .c-the-property-detail-equipment li, .c-the-property-detail-to-know li,"
        " .c-the-property-details-copro li"
    ):
        names, _, value = _text(line).partition(" : ")
        for name in map(bare, names.split(", ")):
            said[name] = said.get(name) or value  # « Garage » may come back without its number
    return said


def _is_all_of_it(rooms: list[str], area: str | None) -> bool:
    """Whether « Chambre 2 (12,6 m2) » and the others make the home, or only a part of it."""
    covered = sum(number(_first(_AREA, room)) or 0 for room in rooms)
    return covered > 0.8 * (number(area) or 0)


def _count(words: str, rooms: Iterable[str]) -> int | None:
    return sum(re.match(words, bare(room)) is not None for room in rooms) or None


def _is_among(name: str, rooms: Iterable[str]) -> bool:
    """« Garage (15,3 m2) », not « Garage à vélos (4 m2) »."""
    return any(re.fullmatch(rf"{name}(?: [0-9].*)?", bare(room)) for room in rooms)


def _parking(said: dict[str, str], rooms: Iterable[str]) -> dict[str, Any]:
    """« Garage : 1 place(s) » and « Parking couvert : 2 place(s) » make 3."""
    names = said.keys() & {"garage", "parking couvert", "parking exterieur", "box ferme"}
    counts = [_first(_SPACES, said[name]) or True for name in names]
    if "double garage" in said and "garage" not in names:
        counts.append(2)
    return labels.parking(*(counts or [_is_among("garage", rooms)]))


def _class(soup: BeautifulSoup, scale: str) -> str | None:
    """A drawing shows the seven classes: that of the home is the only arrow with a dark edge."""
    paths = soup.select(f".c-the-dpe-ges-new-{scale}-svg path")
    fills = [fill for path in paths if (fill := _first(_FILL, str(path.get("style"))))]
    edged = (_CLASSES.get(fill) for fill, following in pairwise(fills) if following == _EDGE)
    return next(filter(None, edged), None)
