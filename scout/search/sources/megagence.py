"""Mégagence, a network of independent agents all over France.

Its pages carry no structured data: everything is read from what they show.
"""

import re
from dataclasses import replace

from bs4 import BeautifulSoup, Tag

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.french import bare
from scout.core.listing import (
    Channel,
    Kind,
    ListingDraft,
    Origin,
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Page
from scout.search.sources.sitemap import SitemapSource
from scout.search.sources.structured import read_html
from scout.search.sources.text import facts, plain, web_addresses

HOME = "https://www.megagence.com"
KINDS = {
    "maison": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "immeuble": Kind.BUILDING,
    "loft-atelier-surface": None,  # to live in or to work in: the address doesn't say which
}
# The list leaves out the « www » where the pages are, and sometimes writes a postcode twice.
ADDRESS = re.compile(
    rf"https://(?:www\.)?megagence\.com(/annonces/achat/({'|'.join(KINDS)})"
    r"/([^/?#]+?)(?:-\d{5})?-(\d{5})/(\d+))/?"
)
# A banner also says « Exclusivité ». « Vendu loué » would still be for sale.
_SOLD = re.compile(r"vendue?|sous (?:compromis|offre)")
# « …/dpe/fr/DPE_v07-2021/C/142/B/9/64 » is the picture of a C for energy and a B for climate.
_CLASSES = re.compile(r"/dpe/[^/]+/[^/]+/([^/]+)/[^/]*/([^/]+)/")
# A sentence that the site adds by itself under the text of the agent.
_FEES = re.compile(r"charges courantes annuelles moyennes de copropriété sont de ([^€]{1,15})€")


class Megagence(SitemapSource):
    info = SourceInfo(
        key="megagence",
        label="Mégagence",
        home=HOME,
        kinds=frozenset(kind for kind in KINDS.values() if kind),
    )
    lists = (f"{HOME}/sitemap.xml",)
    numbered = True

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        path, kind, town, postcode, reference = found.groups()
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            url=HOME + path,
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
        if lead is None:
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        banners = soup.select(".prop-details-bandeau")
        if any(_SOLD.fullmatch(bare(banner.get_text())) for banner in banners):
            raise SoldError("Ce bien est vendu, ou sous compromis.")

        price = soup.select_one(".prop-details-infosbar-price :is([itemprop=price], .no-price)")
        written, features = soup.select(".prop-details-txt > p"), _features(soup)
        if price is None or not written or features.get("Référence") != lead.external_id:
            raise SiteChangedError(CHANGED)
        for hidden in soup.select(".__cf_email__"):  # « [email protected] »
            hidden.decompose()
        description = "\n".join(map(_text, written))

        kind, area = lead.known.kind, features.get("Surface")
        title = _text(soup.select_one(".prop-details-accroche"))
        fees = _FEES.search(description)
        drawn = soup.find("img", src=_CLASSES)
        energy, climate = _CLASSES.search(drawn["src"]).groups() if drawn else (None, None)
        # Left out, because they mean something else than they seem. « Jardin » is there as soon
        # as there is land, « Salles de bain » doesn't always count the shower rooms, « Balcon /
        # Terrasse » is one or the other. The map shows the centre of the town, not the home.
        return replace(
            lead,
            title="" if bare(title) in KINDS else title,  # some only write « APPARTEMENT »
            description=description,
            photos=web_addresses(
                photo.get("src") for photo in soup.select("img.prop-details-carousel-img")
            ),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                city=lead.known.city,  # the page only writes it in capitals
                postcode=lead.known.postcode,
                price=_text(price),
                condo_fees=fees[1] if fees else None,
                living_area=None if kind is Kind.LAND else area,
                land_area=features.get("Surface Terrain", area if kind is Kind.LAND else None),
                rooms=features.get("Nombre de pièces"),
                bedrooms=features.get("Nombre de chambres"),
                # Half of the houses that have « 1 » also have stairs: it is then the number of
                # floors above the ground.
                single_level=(kind is Kind.APARTMENT and features.get("Nombre de niveaux") == "1")
                or None,
                pool="Piscine" in features or None,
                parking_spaces=features.get("Nombre de parkings"),  # garages included
                storage_rooms=labels.ticked({StorageRoom.CELLAR: "Cave" in features}),
                floor=features.get("Etage"),
                lift="Ascenseur" in features or None,
                energy_class=energy,
                ghg_class=climate,
                year_built=features.get("Année de construction"),
                seller=Seller.PROFESSIONAL,
            ),
        )


def _text(element: Tag | None) -> str:
    return plain(element.decode_contents()) if element else ""


def _features(soup: BeautifulSoup) -> dict[str, str]:
    """« Etage : 3 » and « Ascenseur », by name. Not the lists that an agent puts in the text."""
    lines = (" ".join(one.get_text().split()) for one in soup.select(".prop-details-txt > ul > li"))
    return {name: value for name, _, value in (line.partition(" : ") for line in lines)}
