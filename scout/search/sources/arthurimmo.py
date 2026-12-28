"""Arthurimmo, a network of agencies all over France.

Its pages carry no data on the home, neither for search engines nor for their own scripts:
everything is read from what they show, mostly two lists of labels and values. They weigh
2.3 MB, nearly all of it a style sheet: reading one still takes less than a tenth of a second.

« Mise à jour le » moves on its own: it is no date of publication. And no page met so far
says that its home is sold.
"""

import re
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup, Tag

from scout.core.errors import PageGoneError, SiteChangedError
from scout.core.french import bare
from scout.core.listing import (
    Channel,
    Condition,
    Kind,
    ListingDraft,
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
from scout.search.sources.structured import one_line, read_html
from scout.search.sources.text import facts, number, plain, web_addresses

KINDS = {
    "maison": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "immeuble": Kind.BUILDING,
}
# « autre » doesn't say what is for sale: a doubt counts as a yes. Shops, offices and car parks
# have their own word. « neuf » leads to whole programmes, « location » to rentals.
ADDRESS = re.compile(
    rf"https://www\.arthurimmo\.com/annonces/(achat|viager)/({'|'.join(KINDS)}|autre)"
    r"/([^/?#]+)-(\d{5})/(\d+)\.htm"
)
# « Neuf » is also said of an old building done up: it is a state, not an age.
CONDITIONS = {
    "neuf": Condition.GOOD,
    "excellent": Condition.GOOD,
    "bon": Condition.GOOD,
    "a rafraichir": Condition.TO_REFRESH,
    "a renover": Condition.MAJOR_WORKS,
}
# A page only lists what the agency filled in: « Cave : 1 », « Piscine : Oui ». No label of an
# outdoor space has been met yet, nor « ascenseur », « grenier », « jardin » or « parking »:
# they are read as if they were written the same way.
OUTDOOR_SPACES = {
    "balcon": OutdoorSpace.BALCONY,
    "terrasse": OutdoorSpace.TERRACE,
    "loggia": OutdoorSpace.LOGGIA,
}
STORAGE_ROOMS = {
    "cave": StorageRoom.CELLAR,
    "sous sol": StorageRoom.BASEMENT,
    "grenier": StorageRoom.ATTIC,
}
TIMES_A_YEAR = {"an": 1, "trimestre": 4, "mois": 12}


class Arthurimmo(SitemapSource):
    info = SourceInfo(
        key="arthurimmo",
        label="Arthurimmo",
        home="https://www.arthurimmo.com",
        kinds=frozenset(KINDS.values()),
    )
    lists = ("https://www.arthurimmo.com/sitemap.xml",)
    numbered = True

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        sale, kind, town, postcode, reference = found.groups()
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=KINDS.get(kind),
                sale_forms=frozenset({SaleForm.LIFE_ANNUITY}) if sale == "viager" else None,
                city=town.replace("-", " "),
                postcode=postcode,
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:  # the site leads to one of its lists
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        # « Vente Maison de village 4 pièces 96 m2 à Clisson »
        what, at, city = one_line(soup.h1).rpartition(" à ")
        price = soup.select_one("h1 + div > div")  # the first one: buttons come after it
        text = soup.select_one('[x-ref="content"]')
        rows = _rows(soup)
        if not at or price is None or text is None or not rows:
            raise SiteChangedError(CHANGED)

        kind, level = lead.known.kind, rows.get("etage", "")
        # A house has one too: how high it goes, or where its door is.
        floor = labels.floor(level) if kind is Kind.APARTMENT else None
        floors = _count(rows, "nombre d etages")
        fees = _a_year(rows.get("charges de copropriete", ""))
        title, description = _written(text)
        photos, more_photos = _photos(soup, lead.external_id)
        energy_class, ghg_class = _classes(soup)
        return replace(
            lead,
            title=title,
            description=description,
            photos=photos,
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                detached=labels.detached(what),
                condition=CONDITIONS.get(bare(rows.get("etat general", ""))),
                sale_forms=lead.known.sale_forms,
                city=city,
                postcode=lead.known.postcode,
                price=number(one_line(price)),
                # The property tax is sometimes typed in this box too, to the euro.
                condo_fees=None if fees == number(rows.get("taxe fonciere")) else fees,
                living_area=None if kind is Kind.LAND else rows.get("surface habitable"),
                land_area=rows.get("surface terrain"),
                rooms=rows.get("nombre de pieces"),
                bedrooms=rows.get("nombre de chambres"),
                bathrooms=labels.total(
                    _count(rows, "nombre de salles de bain"),
                    _count(rows, "nombre de salles d eau"),
                ),
                # « Rez-de-chaussée » is said of houses with their bedrooms upstairs.
                single_level=bare(level) == "plain pied" or None,
                garden=_has(rows, "jardin"),
                outdoor_spaces=labels.ticked(
                    {space: _has(rows, name) for name, space in OUTDOOR_SPACES.items()}
                ),
                pool=_has(rows, "piscine"),
                orientations=labels.orientations(rows.get("orientation")),
                **labels.parking(_spaces(rows, "garage"), _spaces(rows, "parking")),
                storage_rooms=labels.ticked(
                    {room: _has(rows, name) for name, room in STORAGE_ROOMS.items()}
                ),
                floor=floor,
                top_floor=floor == floors
                if floor is not None and floors and floor <= floors
                else None,
                lift=_has(rows, "ascenseur"),
                energy_class=energy_class,
                ghg_class=ghg_class,
                # « individuel pompe radiateur »: the site cuts the name of a heat pump short.
                heating=labels.heating(
                    rows.get("chauffage", "").replace("pompe", "pompe à chaleur")
                ),
                year_built=rows.get("annee de construction"),
                photo_count=len(photos) + more_photos or None,
                seller=Seller.PROFESSIONAL,
            ),
        )


def _rows(soup: BeautifulSoup) -> dict[str, str]:
    """« Etat général : Bon », from the features of the home then from the details of its price."""
    lines = (line.find_all("div", recursive=False) for line in soup.find_all("li"))
    return {bare(one_line(cells[0])): one_line(cells[1]) for cells in lines if len(cells) == 2}


def _count(rows: dict[str, str], name: str) -> int:
    """« 2 » is two, and « Oui » is one. 0 when the page doesn't say."""
    value = rows.get(name, "")
    return 1 if value == "Oui" else int(number(value) or 0)


def _spaces(rows: dict[str, str], name: str) -> int | bool:
    """« Garage : Oui » comes with « Nb garage : 2 ». True when it comes alone."""
    return _count(rows, f"nb {name}") or rows.get(name) == "Oui" or _count(rows, name)


def _has(rows: dict[str, str], name: str) -> bool | None:
    """Never « no »: a pool that a whole description praises may be missing from the list."""
    return _count(rows, name) > 0 or None


def _a_year(fees: str) -> float | None:
    """« 90,00 € / mois » is 1 080. None when nothing says how often they are paid."""
    amount, _, period = fees.partition("/")
    euros, times = number(amount), TIMES_A_YEAR.get(period.strip())
    return euros * times if euros and times else None


def _written(text: Tag) -> tuple[str, str]:
    """The title that the agency gave, alone on a first line in bold, and its description."""
    whole, bold = plain(text.decode_contents()), text.b
    first, _, rest = whole.partition("\n")
    is_title = bold is not None and first == " ".join(plain(bold.decode_contents()).split())
    return (first, rest.strip()) if is_title else ("", whole)


def _photos(soup: BeautifulSoup, reference: str) -> tuple[tuple[str, ...], int]:
    """Those of this home that the page shows, five at most, then how many more it has: « +4 »."""
    shown = web_addresses(
        image.get("src") for image in soup.select(f'img[src*="/biens/{reference}/"]')
    )
    links = map(one_line, soup.select(f'a[href$="/{reference}/photos.htm"]'))
    more = (re.fullmatch(r"\+(\d{1,3})", link) for link in links)
    return shown, sum(int(found[1]) for found in more if found)


def _classes(soup: BeautifulSoup) -> tuple[str | None, str | None]:
    """The classes of energy and of climate.

    The address of a badge tells the first one. The second is only in a drawing of the scale:
    it is the one letter that has a figure beside it.
    """
    badge, scale = soup.select_one('img[src*="/badge/dpe?"]'), soup.find("g", id="GES")
    energy = parse_qs(urlsplit(str(badge["src"])).query).get("letter") if badge else None
    letters = scale.find_all("g", recursive=False) if scale else []
    marked = [letter for letter in letters if letter.find("g")]
    climate = one_line(marked[0].find("text")) if len(marked) == 1 else None
    return energy[0] if energy else None, climate
