"""E-comouest, who makes the sites of agencies in the west of France.

All the addresses are made alike. « /r7-i1-maisons-a-vendre.html » is the first page of section 7
of the menu, and « /b587-u7-maison-clisson.html » home 587, as section 7 shows it. A home has one
address in each section where it stands: those for sale, for rent, already sold.

The site map is left aside. Nobody keeps it up: one holds only homes that are gone, and another
thousands of pages written by whoever broke into the site.
"""

import re
from dataclasses import replace
from html import unescape

from scout.core.agency import Clues
from scout.core.errors import PageGoneError
from scout.core.french import bare
from scout.core.geo import load_towns, name_key
from scout.core.listing import Channel, ListingDraft, Origin
from scout.core.state import SourceInfo
from scout.search.local.anypage import read_any
from scout.search.local.base import AgencySource, is_readable, links, named_links, own_path
from scout.search.sources.base import GONE, Fetch, Page
from scout.search.sources.text import facts

LIST = re.compile(r"r(?P<section>\d{1,5})-i(?P<page>\d{1,4})-(?P<words>[^/]*)\.html")
LISTING = re.compile(r"b(?P<listing>\d{1,9})-u(?P<section>\d{1,5})-[^/]*\.html")
_TITLE = re.compile(r"<title>\s*Vente (?P<kind>\S{1,30}) (?P<town>[^<]{1,60}?) - ", re.I)
_MOST_LISTS = 12  # in a menu. The longest so far has eight, one for each size of apartment

# What the address and the words of a list say, once ``bare``.
_FOR_SALE = re.compile(
    r"\b(?:acheter|achats?|ventes?|a vendre|biens|maisons?|appartements?|studios?|terrains?"
    r"|immeubles?|villas?|demeures?|proprietes?)\b"
)
_NOT_FOR_US = re.compile(
    r"\b(?:locations?|louer|louee?s?|vendue?s?|realisees?|loca(?:l|ux)|commerces?|bureaux?|fonds"
    r"|garages?|parkings?|programmes?|neufs?)\b"
)


class Ecomouest:
    key = "ecomouest"

    def knows(self, home: Page) -> bool:
        """By the signature at the foot of its pages."""
        return "e-comouest" in home.text.lower()

    async def look(self, info: SourceInfo, home: Page, fetch: Fetch) -> Clues | None:
        """The town is not asked for: many agencies write a district, or « Centre », in its place.
        The address is proof enough that a page is that of a home."""
        clues = Clues(lists=_lists_for_sale(info, home))
        if not 0 < len(clues.lists) <= _MOST_LISTS:
            return None
        return clues if await is_readable(self.source(info, clues), fetch, placed=False) else None

    def source(self, info: SourceInfo, clues: Clues) -> "EcomouestSite":
        return EcomouestSite(info, clues)


class EcomouestSite(AgencySource):
    numbered = True

    def __init__(self, info: SourceInfo, clues: Clues) -> None:
        super().__init__(info, clues)
        self._sections = {found["section"] for url in clues.lists if (found := _list(info, url))}

    def read_address(self, url: str) -> ListingDraft | None:
        """Only in the sections for sale: this address says where the home stands, and no more."""
        found = LISTING.fullmatch(own_path(url, self.info) or "")
        if found is None or found["section"] not in self._sections:
            return None
        return ListingDraft(
            source=self.info.key, external_id=found["listing"], channel=Channel.SITE, url=url
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:
            raise PageGoneError(GONE)
        draft = read_any(page, source=self.info.key, external_id=lead.external_id)
        return _in_its_town(draft, page)

    def next_page(self, page: Page, first: str, number: int) -> str | None:
        """On most of these sites, an arrow leads there, without a word."""
        section = _list(self.info, first)["section"]
        for url in links(page):
            found = _list(self.info, url)
            if found and (found["section"], found["page"]) == (section, str(number)):
                return url
        return None


def _list(info: SourceInfo, url: str) -> re.Match[str] | None:
    return LIST.fullmatch(own_path(url, info) or "")


def _in_its_town(draft: ListingDraft, page: Page) -> ListingDraft:
    """« Vente Maison VERTOU - À dix minutes de Clisson »: the title begins with the right town."""
    title, city = _TITLE.search(page.text), draft.known.city
    said = unescape(title["town"]) if title else ""
    if not said or city is None or name_key(city) in name_key(said):
        return draft
    towns = [
        town.name for town in load_towns().named(said) if name_key(town.name) == name_key(said)
    ]
    others = tuple(f for f in draft.facts if f.name not in ("city", "postcode", "insee"))
    placed = facts(Origin.FIELD, city=towns[0] if len(towns) == 1 else None)
    return replace(draft, facts=(*others, *placed))


def _lists_for_sale(info: SourceInfo, home: Page) -> tuple[str, ...]:
    """All those of the menu: on some sites, « Acheter » does not hold what the others do."""
    lists: dict[str, str] = {}
    for url, words in named_links(home):
        found = _list(info, url)
        if found and found["page"] == "1":
            said = bare(f"{found['words']} {words}")
            if _FOR_SALE.search(said) and not _NOT_FOR_US.search(said):
                lists.setdefault(found["section"], url)
    return tuple(lists.values())
