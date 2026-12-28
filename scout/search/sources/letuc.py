"""Le Tuc, a network of agencies.

Its pages carry no structured data. They come from a program that many agencies use, whose
code names each row of its tables: most facts are read there.
"""

import re
from collections.abc import Iterable
from dataclasses import replace
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.french import bare
from scout.core.geo import Town, load_towns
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
from scout.core.mentions import OUTRIGHT
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Page
from scout.search.sources.sitemap import SitemapSource
from scout.search.sources.structured import one_line, read_html
from scout.search.sources.text import facts, number, plain, web_addresses

HOME = "https://www.letuc.com"
_NAMES = {
    Kind.HOUSE: "maison villa maison-de-village propriete mas ferme bastide chateau chalet"
    " viager-maison demeure longere",
    Kind.APARTMENT: "appartement duplex studio rez-de-jardin triplex loft",
    Kind.LAND: "terrain terrain-a-batir terrain-de-loisir terrain-agricole",
    Kind.BUILDING: "immeuble",
}
# Not « autre », « viager » nor « rez-de-villa », which may be either: no kind for them.
KINDS = {name: kind for kind, names in _NAMES.items() for name in names.split()}
# A department and no postcode. The numbers before the town and the type are those of the site.
ADDRESS = re.compile(
    rf"{re.escape(HOME)}/vente/(?P<department>[^/-]*)-[^/]*/\d*-(?P<town>[^/]*)"
    r"/\d+-(?!(?:box|cave|garage|parking)/)(?P<type>[^/]+)/t(?P<rooms>\d*)"
    r"/(?P<reference>\d+)-(?P<title>[^/?#]*)/?"
)
# « Exclusif », « Nouveauté » and « Coup de coeur » stand at the same place.
_SOLD = {
    "property-status--sold",
    "property-status--under--commitment",
    "property-status--3",  # « Sous-offre »
    "property-status--4",
    "property-status--5",
    "vendu",
    "sous compromis",
    "sous offre",
}
_NOTICES = (
    "Les informations sur les risques auxquels ce bien est exposé",
    "Annonce proposée par un agent commercial",
)


class LeTuc(SitemapSource):
    info = SourceInfo(key="letuc", label="Le Tuc", home=HOME, kinds=frozenset(KINDS.values()))
    lists = (f"{HOME}/sitemap.xml",)
    numbered = True

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        kind, town = KINDS.get(found["type"]), found["town"].replace("-", " ")
        department = found["department"].upper()
        # Never « vendu »: many titles say it, some of them of a home that is still for sale.
        words = f"{found['type']} {found['title']}".replace("-", " ")
        return ListingDraft(
            source=self.info.key,
            external_id=found["reference"],
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=kind,
                sale_forms=labels.ticked(
                    {form: bool(said.search(words)) for form, said in OUTRIGHT.items()}
                ),
                city=town,
                insee=_only(t for t in load_towns().named(town) if t.insee.startswith(department)),
                rooms=_rooms(kind, found["rooms"]),
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:  # the site leads to something else
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        banner, heading = soup.select_one(".detail-3__status"), soup.select("h1 > span")
        rows = _rows(soup)
        if banner is None or not heading or "cp" not in rows:
            raise SiteChangedError(CHANGED)
        states = banner.select(".property-status")
        if _SOLD & {word for one in states for word in (*one["class"], bare(one_line(one)))}:
            raise SoldError("Ce bien est vendu, ou sous compromis.")

        kind, rooms = lead.known.kind, rows.get("nbpiecees")
        city, postcode = one_line(heading[-1]).partition(" (")[0], rows["cp"]
        # « NON » proves nothing: a page may say it of a balcony that it counts elsewhere.
        has = {name for name, value in rows.items() if value == "OUI"}
        view = bare(rows.get("vue", ""))
        # The classes are images that robots.txt closes. The law has the two worst ones written.
        worst = re.search(
            r"excessive classe ([fg])\b", bare(one_line(soup.select_one(".energy__label")))
        )
        text, where = soup.select_one(".detail-3__text"), soup.select_one(".module-map-poi")
        return replace(
            lead,
            title=one_line(heading[0]) if len(heading) > 1 else "",
            description=_written(plain(text.decode_contents())) if text else "",
            photos=web_addresses(
                # The site has them in this size too, for smaller screens.
                urljoin(page.url, str(image["data-src"])).replace("/1600xauto/", "/992xauto/")
                for image in soup.select('.detail-3__slide-2 img[data-src*="/images/biens/"]')
            ),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                detached=False if number(rows.get("mitoyens")) else None,
                city=city,
                postcode=postcode,
                # The address gave one too, which would win over a town corrected since.
                insee=_only(load_towns().named(city, postcode)),
                latitude=where.get("data-lat") if where else None,
                longitude=where.get("data-lng") if where else None,
                price=number(one_line(soup.select_one(".main-info__price")))
                or rows.get("prix_honoraires_inclus")
                or rows.get("prix_vente"),
                # Not the row « Charges », which doesn't say of how many months.
                condo_fees=rows.get("copropriete_quote_part"),
                living_area=None if kind is Kind.LAND else rows.get("surf"),
                land_area=rows.get("surfterrn"),
                rooms=_rooms(kind, rooms),
                # The only room of a studio is counted as a bedroom too.
                bedrooms=None
                if kind is Kind.APARTMENT and rooms == "1"
                else rows.get("nbchambres"),
                bathrooms=labels.total(rows.get("nbsdb"), rows.get("nbse")),
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: "balcon" in has,
                        OutdoorSpace.TERRACE: "terrasse" in has,
                    }
                ),
                pool="piscine" in has or None,  # on no page seen so far: named as the others are
                orientations=labels.orientations(rows.get("exposition")),
                views=labels.ticked(
                    {View.OPEN: "degagee" in view, View.NOT_OVERLOOKED: "sans vis a vis" in view}
                ),
                parking_spaces=labels.total(rows.get("nb_garage"), rows.get("nb_parking")),
                storage_rooms=labels.ticked({StorageRoom.CELLAR: "cave" in has}),
                # That of a house is its upper floor, not the one where it is.
                floor=labels.floor(rows.get("nbetage")) if kind is Kind.APARTMENT else None,
                lift="ascenseur" in has or None,
                energy_class=worst[1] if worst else None,
                # Not the row « Type », where « Convecteur » goes with gas too. And an air
                # conditioner that heats has to be reversible.
                heating=labels.heating(
                    rows.get("mode_chauffage", "").replace("Climatisation", "réversible"),
                    rows.get("format_chauffage"),
                ),
                year_built=rows.get("annee_cons"),
                seller=Seller.PROFESSIONAL,
            ),
        )


def _rooms(kind: Kind | None, count: str | None) -> str | None:
    """A house of a single room is most often one whose rooms nobody counted."""
    return None if kind is Kind.HOUSE and count == "1" else count


def _only(towns: Iterable[Town]) -> str | None:
    """The code of the town. None when there are several, or none."""
    codes = [town.insee for town in towns]
    return codes[0] if len(codes) == 1 else None


def _rows(soup: BeautifulSoup) -> dict[str, str]:
    """The tables of the page, by the name that its code gives to a row: « cp » for the postcode."""
    return {
        name.removeprefix("table-aria__tr--").lower(): one_line(value)
        for value in soup.select(".table-aria__td--value")
        for name in value.parent.get("class", ())
    }


def _written(text: str) -> str:
    """Nothing, when the agent wrote nothing: the site adds its own notices to that too."""
    own = (line for line in text.splitlines() if not line.startswith(_NOTICES))
    return text if any(map(str.isalnum, "".join(own))) else ""
