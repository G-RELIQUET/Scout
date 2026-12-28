"""Noovimo, a network of independent agents, mostly in the west of France.

Its structured data only hold the essential. The rest is in rows of a label and a value: a
« 0 » there is what nobody filled in, and a box that isn't ticked has no row at all.
"""

import re
from dataclasses import replace

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.french import bare
from scout.core.listing import (
    Channel,
    Kind,
    ListingDraft,
    Origin,
    OutdoorSpace,
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Page, says_less
from scout.search.sources.sitemap import SitemapSource
from scout.search.sources.structured import dig, json_ld, of_type, read_html
from scout.search.sources.text import facts, moment, number, plain, web_addresses

KINDS = {
    "maisonvilla": Kind.HOUSE,
    "chateau": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "immeuble": Kind.BUILDING,
    "boutique": Kind.OTHER,
    "bureaux": Kind.OTHER,
    "cave": Kind.OTHER,
    "local": Kind.OTHER,
    "parkingbox": Kind.OTHER,
}
ADDRESS = re.compile(
    r"https://www\.noovimo\.fr/biens-a-vendre/([0-9]+)-([a-z]+)"
    r"(?:-([0-9]+)-pieces?)?(?:-([^/?#]+))?/?"
)
_SOLD = {"vendu", "vendue", "sous compromis", "sous offre", "sold"}
_CUT_TITLE = 59  # characters. The site stops after 60, in the middle of a word or on a space


class Noovimo(SitemapSource):
    info = SourceInfo(
        key="noovimo",
        label="Noovimo",
        home="https://www.noovimo.fr",
        kinds=frozenset(KINDS.values()) - {Kind.OTHER},
    )
    lists = ("https://www.noovimo.fr/sitemap.xml",)
    numbered = True

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        reference, word, rooms, town = found.groups()
        kind = KINDS.get(word)  # « inconnu » when the agent did not say: the page may
        if kind is Kind.OTHER:
            return None
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=kind,
                city=(town or "").replace("-", " "),
                rooms=rooms,
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:  # the site leads to its list
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        item = of_type(json_ld(soup), "RealEstateListing")
        if item is None:
            raise SiteChangedError(CHANGED)
        badges = {bare(badge.get_text()) for badge in soup.select(".ac_gallery .re01_show")}
        if _SOLD & {*badges, bare(str(item.get("listingStatus")))}:
            raise SoldError("Ce bien est vendu, ou sous compromis.")

        rows = (
            [plain(cell.get_text()) for cell in row.select(".ac_list-item_txt")]
            for row in soup.select(".ac_list-item")
        )
        more = dict(row for row in rows if len(row) == 2)
        written = soup.select_one(".ac_description .w-richtext")
        if not more or written is None:
            says_less(self.info, page)

        def figure(label: str) -> float:
            """0 when the page does not say."""
            return number(more.get(label)) or 0

        # « maison/villa à vendre à Angers (49000) — 5 pièce(s), 98 m². » is made by the site,
        # and says the rooms: the field meant for them is always empty.
        said = plain(dig(item, "description"))
        kind = KINDS.get(bare(said.partition(" à vendre")[0]).replace(" ", ""), lead.known.kind)
        rooms = re.search(r"([0-9]{1,3}) pièce", said)
        area = number(dig(item, "floorSize", "value"))
        title = soup.h1.get_text() if soup.h1 else ""
        floor = labels.floor(more.get("Étage"))
        # Some agents count the ground floor as a level, others don't: enough to know that
        # there are floors above, never that there are none.
        is_below = floor is not None and figure("Nombre de niveaux") > floor + 1
        monthly = figure("Charges") if "/mois" in more.get("Charges", "") else 0
        classes = dict(re.findall(r'var (DPE|GES)_LETTRE\s*=\s*"([^"]*)"', page.text))
        return replace(
            lead,
            title=plain(title) + "…" * (len(title) >= _CUT_TITLE),
            description=plain(written.decode_contents()) if written else "",
            published_at=moment(dig(item, "datePosted")),
            photos=web_addresses(
                photo.get("src") for photo in soup.select(".ac_gallery .w-lightbox img")
            ),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                city=plain(dig(item, "address", "addressLocality")),
                postcode=dig(item, "address", "postalCode"),
                price=dig(item, "offers", "price"),
                condo_fees=figure("Charges annuelles copropriété") or 12 * monthly,
                # For a plot, the site repeats the area of the land here.
                living_area=None if kind is Kind.LAND else area,
                land_area=figure("Surface terrain") or (area if kind is Kind.LAND else None),
                rooms=rooms and rooms[1],
                bedrooms=number(dig(item, "numberOfBedrooms")) or None,
                bathrooms=labels.total(
                    more.get("Nb de salle de bains"), more.get("Nb de salle d'eau")
                ),
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: figure("Nb de balcons") > 0,
                        # Often beside « Nombre de terrasses : 0 ».
                        OutdoorSpace.TERRACE: more.get("Terrasse") == "Oui",
                    }
                ),
                pool=more.get("Piscine") == "Oui" or None,
                orientations=labels.orientations(more.get("Exposition")),
                parking_spaces=labels.total(more.get("Nb de parkings"), more.get("Nb de boxes")),
                storage_rooms=labels.ticked({StorageRoom.CELLAR: more.get("Cave") == "Oui"}),
                floor=floor,
                top_floor=False if is_below else None,
                lift=more.get("Ascenseur") == "Oui" or None,
                energy_class=classes.get("DPE"),
                ghg_class=classes.get("GES"),
                heating=labels.heating(more.get("Mode de chauffage"), more.get("Énergie")),
                year_built=figure("Année de construction"),
                seller=Seller.PROFESSIONAL,
            ),
        )
