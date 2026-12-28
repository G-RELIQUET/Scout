"""KW France, the agencies of Keller Williams.

A page hands the whole record of the home to its own scripts, as JSON in base64. Search engines
get much less of it: for a plot or a building, the price and nothing else.
"""

import json
import re
from base64 import b64decode
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.geo import blurred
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
    View,
)
from scout.core.state import SourceInfo
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Page, says_less
from scout.search.sources.sitemap import SitemapSource
from scout.search.sources.structured import dig, dig_list, json_ld, of_type, read_html
from scout.search.sources.text import facts, moment, number, plain, web_addresses

HOME = "https://www.kwfrance.com"
KINDS = {
    "appartement": Kind.APARTMENT,
    "maison": Kind.HOUSE,
    "immeuble": Kind.BUILDING,
    "terrain": Kind.LAND,
}
# The second letter of a reference, for the addresses that say nothing else: « /vente/,VM99001 ».
LETTERS = {"A": Kind.APARTMENT, "M": Kind.HOUSE, "I": Kind.BUILDING, "T": Kind.LAND}
ADDRESS = re.compile(
    r"https://www\.kwfrance\.com/(?:fr/)?(vente|viager)/([^/?#\s]*),([VG]([AMIT])\d+)/?"
)
# « maison-mitoyenne-1-cote-5-pieces-nantes-44000 », « terrain-650-00-m2-guerande-44350 »
SLUG = re.compile(r"([a-z]++)(.*?)-(?:(\d+)-pieces?|(\d+(?:-\d\d)?)-m2)-(.+?)(?:-(\d{5}))?")
DATA = re.compile(r'_TEMPLATE_DATA\s*=\s*JSON\.parse\(\w+\("([A-Za-z0-9+/=]+)"')

SOLD = (24, 1000, 1001)  # « Sous offre », « Sous compromis », « Vendu »
# The page never explains the numbers of these two. Those of the agencies made with the same
# program do: « A rafraîchir », « Petits travaux à prévoir », « Géothermie »…
CONDITIONS = {
    1: Condition.GOOD,
    2: Condition.TO_REFRESH,
    3: Condition.TO_REFRESH,
    4: Condition.MAJOR_WORKS,
    5: Condition.GOOD,
    6: Condition.GOOD,
    7: Condition.MAJOR_WORKS,
    8: Condition.GOOD,
}
HEATING = {
    1: "électrique",
    2: "gaz",
    3: "géothermie",
    4: "fioul",
    5: "bois",
    7: "solaire",
    8: "pompe à chaleur",
    11: "aérothermie",
    12: "granulés",
    13: "réversible",
    15: "réseau de chaleur urbain",
}
YES_OR_NO = {1: True, 2: False}  # 0 when nobody answered


class KwFrance(SitemapSource):
    info = SourceInfo(key="kwfrance", label="KW France", home=HOME, kinds=frozenset(KINDS.values()))
    lists = (f"{HOME}/sitemap.xml",)

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        sale, slug, reference, letter = found.groups()
        said = SLUG.fullmatch(slug)
        word, about, rooms, area, town, postcode = said.groups("") if said else [""] * 6
        kind = KINDS.get(word) or LETTERS[letter]
        area = area.replace("-", ".")
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            # Where the page is. Without « /fr », as in the list, an address only leads there.
            url=f"{HOME}/fr/{sale}/{slug},{reference}",
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=kind,
                detached=labels.detached(about),
                sale_forms=labels.ticked({SaleForm.LIFE_ANNUITY: sale == "viager"}),
                city=town.replace("-", " "),
                postcode=postcode,
                living_area=None if kind is Kind.LAND else area,
                land_area=area if kind is Kind.LAND else None,
                rooms=rooms,
                single_level="plain-pied" in about or None,
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:
            raise PageGoneError(GONE)
        item = of_type(json_ld(read_html(page.text)), "Product")
        if item is None:
            raise SiteChangedError(CHANGED)
        data = _data(page.text)
        record = dig(data, "prodId", lead.external_id)
        if not dig(record, "prod_ref"):
            says_less(self.info, page)
            record = None

        def told(name: str) -> float:
            """The number in a field. 0 when nobody filled it in."""
            return number(dig(record, name)) or 0

        def chosen(name: str) -> Any:
            """What the page shows for the choice made in a field: « Sud-Ouest »."""
            return dig(data, "type", name, str(int(told(name))), "label", "fr")

        if told("promo") in SOLD:
            raise SoldError("Ce bien est vendu, ou sous compromis.")

        home, known, kind = dig(item, "offers", "itemOffered"), lead.known, lead.known.kind
        area = told("surface") or dig(home, "floorSize", "value")  # there, without its decimals
        legal = plain(dig(record, "legal", "fr"))
        floor, floors = told("floor"), told("floors")
        # When nothing counts the floors of the building, nobody filled in that of the flat either.
        on_the_ground = kind is Kind.APARTMENT and number(dig(record, "floor")) == 0 < floors
        # Upstairs, the garden of a flat is the one of the residence.
        is_shared = kind is Kind.APARTMENT and floor > 0 and told("garden") == 1
        return replace(
            lead,
            title=plain(dig(record, "title", "fr")),  # « title_auto » is the site's own
            description=plain(dig(record, "details", "fr")),
            published_at=_moment(told("time_online")),
            photos=web_addresses(dig(record, "photos") if record else dig(item, "image")),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                detached=known.detached,
                condition=CONDITIONS.get(told("works")),
                sale_forms=known.sale_forms,
                city=dig(record, "city") or dig(home, "address", "addressLocality"),
                postcode=dig(record, "cp") or dig(home, "address", "postalCode"),
                **_spot(dig(record, "geoloc")),
                # Of a life annuity, it is only what is paid the first day.
                price=None if known.sale_forms else dig(item, "offers", "price"),
                # The page shows the field « charges » as those of a month. Agents also fill it in
                # with those of a quarter or of a year.
                condo_fees=_found(r"budget prévisionnel ([\d .,]+) €/an", legal),
                living_area=None if kind is Kind.LAND else area,
                land_area=told("land"),
                rooms=dig(home, "numberOfRooms"),
                bedrooms=told("rooms2") or None,
                bathrooms=told("sdb") + told("sde") or None,
                # « Plain-pied », and « semi-plain-pied »: with a bedroom on the ground floor.
                single_level=told("storey") in (1, 3) or known.single_level,
                garden=None if is_shared else YES_OR_NO.get(told("garden")),
                garden_area=None if is_shared else told("garden2"),
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: told("balcony") + told("balcony2") > 0,
                        OutdoorSpace.TERRACE: told("terrasse2") > 0,
                    }
                ),
                pool=YES_OR_NO.get(told("pool")),
                orientations=labels.orientations(chosen("exposition")),
                views=labels.ticked({View.OPEN: chosen("view") in ("Dégagée", "Panoramique")}),
                parking_spaces=told("park_int") + told("park_ext") or None,
                storage_rooms=labels.ticked(
                    {
                        StorageRoom.CELLAR: told("cave") == 1,
                        StorageRoom.ATTIC: told("attic") == 1,
                    }
                ),
                floor=floor if floor or on_the_ground else None,
                top_floor=floor == floors if 0 < floor <= floors or on_the_ground else None,
                lift=YES_OR_NO.get(told("lift")),
                energy_class=_found(r"Classe énergie ([A-G])\b", legal),
                ghg_class=_found(r"Classe climat ([A-G])\b", legal),
                heating=labels.heating(
                    *(HEATING.get(number(one)) for one in dig_list(record, "heat")),
                    "collectif" if told("heat_type") == 2 else None,
                ),
                year_built=told("year"),
                seller=Seller.PROFESSIONAL,
            ),
        )


def _spot(where: Any) -> dict[str, Any]:
    """Its position. When the agency hides it, the site draws one around it, another one at each
    visit: with a ``radius`` of 1, two for one home were 3.4 kilometres apart. Beyond that, the
    centre of the town is as good."""
    latitude, longitude = dig(where, "latitude"), dig(where, "longitude")
    if dig(where, "approx"):
        try:
            if not float(dig(where, "radius")) <= 1:
                return {}
            latitude, longitude = blurred(float(latitude), float(longitude))
        except (TypeError, ValueError, OverflowError):  # a figure of 400 digits is none
            return {}
    return {"latitude": latitude, "longitude": longitude}


def _data(text: str) -> Any:
    """What the page hands to its own scripts: this listing, others like it, and the words for
    each choice. None when it isn't there: that may change any day."""
    found = DATA.search(text)
    try:
        return json.loads(b64decode(found[1])) if found else None
    except (ValueError, RecursionError):
        return None


def _moment(seconds: float) -> datetime | None:
    with suppress(ValueError, OverflowError, OSError):  # a date that no calendar holds
        return moment(datetime.fromtimestamp(seconds, UTC).isoformat())
    return None


def _found(pattern: str, text: str) -> str | None:
    found = re.search(pattern, text)
    return found[1] if found else None
