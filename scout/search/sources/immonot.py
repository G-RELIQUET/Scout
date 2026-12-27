"""Immonot, where notaries all over France put up for sale what their clients entrust to them.

The data that its pages hand to their own scripts say nothing of the home, and those for
search engines little more than its town, its price and its text: the rest is read from what
the page shows.
"""

import re
from dataclasses import replace
from urllib.parse import parse_qsl

from bs4 import BeautifulSoup, Tag

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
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
from scout.search.sources.base import CHANGED, GONE, Page, says_less
from scout.search.sources.sitemap import SitemapSource
from scout.search.sources.structured import dig, json_ld, of_type, one_line, read_html
from scout.search.sources.text import facts, plain, web_addresses

HOME = "https://www.immonot.com"
KINDS = {
    "maison": Kind.HOUSE,
    "propriete": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "immeuble": Kind.BUILDING,
    "terrain-a-batir": Kind.LAND,
    "terrain-de-loisirs-bois-etangs": Kind.LAND,
    # Left open: a farm or its fields, an estate or its vines, a shop or a home that fits
    # nowhere else.
    "bien-agricole": None,
    "propriete-viticole": None,
    "divers": None,
}
DEPARTMENTS = """
    ain aisne allier alpes-de-haute-provence alpes-maritimes ardeche ardennes ariege aube aude
    aveyron bas-rhin bouches-du-rhone calvados cantal charente charente-maritime cher correze
    corse-du-sud cote-d-or cotes-d-armor creuse deux-sevres dordogne doubs drome essonne eure
    eure-et-loir finistere gard gers gironde guadeloupe guyane haut-rhin haute-corse haute-garonne
    haute-loire haute-marne haute-saone haute-savoie haute-vienne hautes-alpes hautes-pyrenees
    hauts-de-seine herault ille-et-vilaine indre indre-et-loire isere jura la-reunion landes
    loir-et-cher loire loire-atlantique loiret lot lot-et-garonne lozere maine-et-loire manche
    marne martinique mayenne mayotte meurthe-et-moselle meuse morbihan moselle nievre nord oise
    orne paris pas-de-calais puy-de-dome pyrenees-atlantiques pyrenees-orientales rhone
    saone-et-loire sarthe savoie seine-et-marne seine-maritime seine-saint-denis somme tarn
    tarn-et-garonne territoire-de-belfort val-d-oise val-de-marne var vaucluse vendee vienne
    vosges yonne yvelines
"""
# Not listed: rentals, shops and garages. A department ends every address, and the shortest
# town before one is the right one: « saint-denis-seine-saint-denis » is Saint-Denis.
ADDRESS = re.compile(
    r"https://www\.immonot\.com/immobilier-(?:notaire|vente-interactive)/detail/([^/?#]+)"
    rf"/(achat|viager)-({'|'.join(KINDS)})(?:-a-vendre|-en-vente-interactive)?"
    rf"-([0-9]{{5}})-([^/?#]+?)(?:-(?:{'|'.join(DEPARTMENTS.split())}))?\.html"
)


# « Correct » is not there: it may be anything.
CONDITIONS = {
    "Excellent": Condition.GOOD,
    "Bon": Condition.GOOD,
    "Moyen": Condition.TO_REFRESH,
    "À rafraîchir": Condition.TO_REFRESH,
    "À rénover": Condition.MAJOR_WORKS,
}
_PRICE = re.compile(r"([0-9][0-9 \u00a0\u202f]{2,13}) €$")


class Immonot(SitemapSource):
    info = SourceInfo(
        key="immonot",
        label="Immonot",
        home=HOME,
        kinds=frozenset({Kind.HOUSE, Kind.APARTMENT, Kind.LAND, Kind.BUILDING}),
    )
    lists = (f"{HOME}/sitemap.xml",)

    def follows(self, url: str) -> bool:
        """Not the new programmes, nor the notaries, nor the towns."""
        return "/annonce_detail_ancien/" in url

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        reference, deal, word, postcode, town = found.groups()
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=KINDS[word],
                sale_forms=labels.ticked(
                    {
                        SaleForm.LIFE_ANNUITY: deal == "viager",
                        SaleForm.AUCTION: "-vente-interactive" in url,
                    }
                ),
                city=town.replace("-", " "),
                postcode=postcode,
            ),
        )

    def read_entry(self, url: str, title: str) -> ListingDraft | None:
        """« Maison à vendre Angers (49000) Maine-et-Loire 6 pièces 132 m² 312 000 € ».

        Not the area: it may be the one of the land.
        """
        lead, price = self.read_address(url), _PRICE.search(title)
        if lead is None or price is None or lead.known.sale_forms:
            return lead
        return replace(lead, facts=(*lead.facts, *facts(Origin.ADDRESS, price=price[1])))

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        shown = _characteristics(soup)
        if not shown:
            raise SiteChangedError(CHANGED)
        sale = of_type(json_ld(soup), "BuyAction")
        if sale is None:
            says_less(self.info, page)
        home, address = dig(sale, "object"), dig(sale, "location", "address")
        status = str(dig(home, "offers", "availability")).rsplit("/", 1)[-1]
        if status in ("SoldOut", "OutOfStock", "Discontinued"):
            raise SoldError("Ce bien n'est plus à vendre.")

        kind, forms = lead.known.kind, lead.known.sale_forms
        price = dig(sale, "price") or one_line(soup.select_one(".hero-detail-content-prix-title"))
        postcode = dig(address, "postalCode") or lead.known.postcode
        # The link to the public site on risks. Its position is the centre of the town.
        link = soup.select_one('a[href*="codeInsee="]')
        town = dict(parse_qsl(link["href"].partition("?")[2])) if link else {}
        ticked = {one_line(one) for one in _under(soup, "Les +", "li")}
        text = soup.select_one(".page-content .whitespace-pre-line")
        for link in text.select("a") if text else ():
            link.decompose()  # « Afficher tout le descriptif » of an auction, on another site
        return replace(
            lead,
            description=plain(text.decode_contents() if text else dig(home, "description")),
            photos=web_addresses(image.get("src") for image in soup.select("a.lg-item img")),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                condition=CONDITIONS.get(shown.get("État général", "")),
                sale_forms=forms,
                city=dig(address, "addressLocality") or lead.known.city,
                postcode=postcode,
                insee=town.get("codeInsee") if town.get("postCode") == postcode else None,
                # With the fees for the sale, without those for the deed. What is paid at once
                # for an annuity, and the first bid of an auction, are no price.
                price=None if forms else price,
                condo_fees=next(
                    (
                        one_line(one.find_next_sibling("dd"))
                        for one in _under(soup, "Bien en copropriété", "dt")
                        if "charges prévisionnelles annuelles" in one_line(one)
                    ),
                    None,
                ),
                living_area=None if kind is Kind.LAND else shown.get("Surface habitable"),
                # For a flat, it is the land of the whole building.
                land_area=None if kind is Kind.APARTMENT else shown.get("Surface terrain"),
                rooms=shown.get("Nombre de pièces"),
                bedrooms=shown.get("Chambres"),
                bathrooms=labels.total(shown.get("Salles de bain"), shown.get("Salles d'eau")),
                garden="Jardin" in ticked or None,
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: "Balcon" in ticked or "Surface du balcon" in shown,
                        OutdoorSpace.TERRACE: "Terrasse" in ticked
                        or "Surface de la terrasse" in shown,
                        OutdoorSpace.LOGGIA: "Loggia" in ticked,
                    }
                ),
                pool="Piscine" in ticked or None,
                orientations=labels.orientations(shown.get("Orientation")),
                # « 2 places » and « 2 garages » are the same two.
                **labels.parking(
                    shown.get("Places de parking")
                    or shown.get("Garages")
                    or "Parking/garage" in ticked
                ),
                storage_rooms=labels.ticked(
                    {
                        StorageRoom.CELLAR: "Cave" in ticked,
                        StorageRoom.BASEMENT: "Sous-sol" in ticked,
                        StorageRoom.ATTIC: "Grenier" in ticked,
                    }
                ),
                # « Rez-de-chaussée » is what the site says of anything, plots of land included.
                floor=labels.floor(shown.get("Étage")) or None,
                lift="Ascenseur" in ticked or None,
                energy_class=_class(soup, "DPE"),
                ghg_class=_class(soup, "GES"),
                heating=labels.heating(
                    shown.get("Type de chauffage"), *(ticked & {"Chauffage collectif"})
                ),
                year_built=shown.get("Année de construction"),
                seller=Seller.PROFESSIONAL,
            ),
        )


def _under(soup: BeautifulSoup, title: str, name: str) -> list[Tag]:
    """The elements of this name in the part of the page that has this title.

    Further down, the page also shows other homes, with their prices and their photos.
    """
    for heading in soup.select(".page-title"):
        part = heading.find_parent(class_="page-content")
        if part and one_line(heading) == title:
            return part.find_all(name)
    return []


def _characteristics(soup: BeautifulSoup) -> dict[str, str]:
    """« Surface habitable » is « 83 m² ». Several heatings are one text: « Bois ; Fioul »."""
    shown = {}
    for cell in _under(soup, "Caractéristiques", "div"):
        lines = [one_line(one) for one in cell.find_all("p", recursive=False)]
        if len(lines) > 1:
            shown[lines[0]] = " ; ".join(lines[1:])
    return shown


def _class(soup: BeautifulSoup, name: str) -> str | None:
    for figure in soup.select("figure[data-dpe-classe]"):
        if f"({name})" in one_line(figure.find("figcaption")):
            return figure["data-dpe-classe"]
    return None
