"""Propriétés-privées, a network of independent agents all over France.

The address of a listing holds its reference, and nothing else. What other sites say in their
addresses, this one says on a map: the page of any town has a pin for each home of the country.
"""

import asyncio
import re
from dataclasses import replace
from typing import Any

from scout.core.errors import NoHomeError, PageGoneError, SiteChangedError, SoldError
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
from scout.search.sources.base import CHANGED, GONE, Fetch, Page, Survey, Target, says_less
from scout.search.sources.nuxt import NuxtScript
from scout.search.sources.sitemap import distinct, read_sitemap
from scout.search.sources.structured import dig, dig_list, read_html
from scout.search.sources.text import facts, number, plain, web_addresses

ADDRESS = re.compile(r"https://www\.proprietes-privees\.com/annonces/([0-9][0-9A-Z-]{1,30})/?")
MAP = "https://www.proprietes-privees.com/achat/nantes"
SITEMAP = "https://www.proprietes-privees.com/sitemap.xml"
UNREADABLE = (
    "La liste des annonces de ce site est illisible ou incomplète. Scout réessaiera au prochain"
    " passage. Si ce message reste, mettez Scout à jour."
)

# A text is skipped whole: whatever an agent wrote in there is not a pin. A pin with other
# objects inside is taken without its end: it can't be read, and that shows.
TEXT = r'"(?:[^"\\]++|\\.)*+"?'
PIN = re.compile(rf'{TEXT}|\bproperties[:=](\{{(?:[^{{}}"]++|{TEXT})*+\}}?)', re.S)
# How the names on the map start: « Maison de maître », « Murs »… It has some sixty of them.
# A « Domaine » may be a forest or a house: without a kind, as any new name.
KINDS = {
    Kind.HOUSE: "maison|villa|demeure|propriete|longere|grange|corps de ferme|ferme|fermette|mas"
    "|moulin|chateau|chalet|manoir|bastide|hotel particulier|hameau|mobil home|peniche",
    Kind.APARTMENT: "appartement|loft",
    Kind.LAND: "terrain|etang|lotissement",
    Kind.BUILDING: "immeuble",
    Kind.OTHER: "fonds de commerce|cession de bail|murs|local|entrepot|entreprise|bureaux?"
    "|parking|garage|box|cave",
}
# The names in the pages. « other » may be anything.
PAGE_KINDS = {
    "house": Kind.HOUSE,
    "flat": Kind.APARTMENT,
    "land": Kind.LAND,
    "building": Kind.BUILDING,
    "store": Kind.OTHER,
    "parking": Kind.OTHER,
}
# Other words may exist.
CONDITIONS = {
    "excellent": Condition.GOOD,
    "tres bon": Condition.GOOD,
    "bon": Condition.GOOD,
    "etat moyen": Condition.TO_REFRESH,
    "a rafraichir": Condition.TO_REFRESH,
    "travaux a prevoir": Condition.TO_REFRESH,
    "a renover": Condition.MAJOR_WORKS,
    "a rehabiliter": Condition.MAJOR_WORKS,
}
# « Maison Angers 5 pièce(s) 120 m2 », when the agent gave no title.
MADE_UP = re.compile(
    r"maison|villa|appartement|studio|terrain|immeuble|a|vendre|pieces?|chambres?|s"
    r"|[tf]?[0-9]+|[0-9]*m2"
)
RESIZED = "https://www.proprietes-privees.com/_ipx/w_1024&f_jpeg/"  # how its pages show a photo


class ProprietesPrivees:
    info = SourceInfo(
        key="proprietes_privees",
        label="Propriétés-privées",
        home="https://www.proprietes-privees.com",
        kinds=frozenset({Kind.HOUSE, Kind.APARTMENT, Kind.LAND, Kind.BUILDING}),
    )

    async def discover(self, target: Target, fetch: Fetch) -> Survey:
        """The map tells what is for sale. The site map tells what is still on line.

        One home in ten is missing from the map. The site map has nearly all of them, but not
        where they are, nor which ones are to let: it only prevents a home that has left the
        map from being taken for withdrawn.
        """
        page, sitemap = await fetch.file(MAP), await fetch.file(SITEMAP)
        return await asyncio.to_thread(self._sort, page, sitemap, target)

    def _sort(self, page: bytes, sitemap: bytes, target: Target) -> Survey:
        pins, addresses = _pins(page), read_sitemap(sitemap).addresses
        published = {lead.external_id for lead in distinct(addresses, self.read_address)}
        both = len(published & pins.keys())
        if both <= max(len(pins), len(published)) / 2:  # they hold nearly the same listings
            raise SiteChangedError(UNREADABLE) from LookupError(
                f"{len(pins)} listings on the map, {len(published)} in the site map, {both} in both"
            )
        leads: list[ListingDraft] = []
        listed = unplaced = 0
        answers: dict[tuple[str | None, ...], tuple[bool, bool]] = {}
        for lead in filter(None, map(self._lead, pins, pins.values())):
            known = lead.known
            place = (known.kind, known.city, known.postcode)  # all ``wants`` looks at
            if place not in answers:  # finding a town is slow, and one may have hundreds of them
                answers[place] = bool(target.towns.of(known)), target.wants(lead)
            is_placed, is_wanted = answers[place]
            listed += 1
            unplaced += not is_placed
            if is_wanted:
                leads.append(lead)
        if listed == unplaced:  # the map says its towns otherwise
            raise SiteChangedError(UNREADABLE) from LookupError("no town known on the map")
        return Survey(
            leads=tuple(leads),
            listed=listed,
            unplaced=unplaced,
            online=frozenset(published.union(pins)),
        )

    def _lead(self, reference: str, pin: dict[str, Any]) -> ListingDraft | None:
        """What the map says of a listing. None for a shop or a garage."""
        lead = self.read_address(f"{self.info.home}/annonces/{reference}")
        kind = _kind(pin.get("type"))
        if lead is None or kind is Kind.OTHER:
            return None
        said = facts(
            Origin.ADDRESS,
            kind=kind,
            city=pin.get("locationLabel"),
            postcode=pin.get("locationCode"),
            **_figures(kind, pin),
        )
        return replace(lead, facts=(*lead.facts, *said))

    def read_address(self, url: str) -> ListingDraft | None:
        """Nothing in an address parts a home for sale from a shop or a rental."""
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        return ListingDraft(
            source=self.info.key,
            external_id=found[1],
            channel=Channel.SITE,
            url=url,
            facts=facts(Origin.ADDRESS, transaction=Transaction.SALE),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:
            raise PageGoneError(GONE)
        # The agent and four homes nearby are in there too: only the fields named below are read.
        record = _record(page.text, lead.external_id)
        if not record:
            says_less(self.info, page)
            record = _shown(page.text, lead.external_id)
        if record.get("prestation") == "rent":
            raise NoHomeError("Ce bien est à louer.")
        # A box at « false » is also what an untouched one says: only « true » is kept.
        ticked = {name for name, value in record.items() if value is True}
        if not ticked.isdisjoint(("sold", "commitment", "removed")):
            raise SoldError("Ce bien est vendu, sous compromis ou retiré de la vente.")

        kind = PAGE_KINDS.get(plain(record.get("type")))
        # 0 is also said of a flat on the first floor.
        floor, floors = record.get("floor") or None, record.get("floorsCount")
        # Outside, the places counted for a flat may be those of all its neighbours.
        is_shared = kind is Kind.APARTMENT and record.get("parkingSpaceType") == "extérieur"
        places = None if is_shared else record.get("parkingSpaceCount")
        return replace(
            lead,
            title=_title(record),
            description=plain(record.get("description")),
            photos=tuple(
                f"{RESIZED}{photo}" for photo in web_addresses(dig_list(record, "picturesUrls"))
            ),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                condition=CONDITIONS.get(bare(plain(record.get("internalState")))),
                sale_forms=labels.ticked(
                    {
                        # With a sale paid over years, « vente à terme ».
                        SaleForm.LIFE_ANNUITY: record.get("category") == "life",
                        SaleForm.AUCTION: "auction" in ticked,
                    }
                ),
                # No position: the site gives the one of the town. A flat across the street from
                # an address would be told three kilometres away, and left out.
                city=dig(record, "location", "label"),
                postcode=dig(record, "location", "code"),
                bathrooms=labels.total(record.get("bathroomCount"), record.get("showerRoomCount")),
                # Said too of a house with a bedroom on the ground floor and others upstairs.
                single_level=record.get("style") == "plain-pied" or None,
                garden="privateGarden" in ticked or None,
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: "balcony" in ticked,
                        OutdoorSpace.TERRACE: "terrace" in ticked,
                        OutdoorSpace.LOGGIA: "loggia" in ticked,
                    }
                ),
                pool="swimingpool" in ticked or None,
                orientations=labels.orientations(record.get("exposure")),
                **labels.parking(places or "garage" in ticked),
                storage_rooms=labels.ticked(
                    {
                        StorageRoom.CELLAR: "cellar" in ticked,
                        StorageRoom.BASEMENT: "basement" in ticked,
                        StorageRoom.ATTIC: record.get("attic") == "oui",
                    }
                ),
                floor=floor,
                top_floor=floor == floors if _is_floor_of(floor, floors) else None,
                lift="elevator" in ticked or None,
                energy_class=record.get("dpeIntakeTag"),
                ghg_class=record.get("dpeGesTag"),
                heating=labels.heating(record.get("heating")),
                year_built=record.get("constructionYear"),
                seller=Seller.PROFESSIONAL,
                **_figures(kind, record),
            ),
        )


def _pins(page: bytes) -> dict[str, dict[str, Any]]:
    """What the map says of each listing, by reference, the most recent last."""
    try:
        script = NuxtScript(page.decode("utf-8", "replace"))
        pins = [script.value(found[1]) for found in PIN.finditer(script.body) if found[1]]
    except ValueError as error:
        raise SiteChangedError(UNREADABLE) from error
    pins.sort(key=lambda pin: number(pin.get("id")) or 0)  # some references start again from 1
    return {pin["reference"]: pin for pin in pins if isinstance(pin.get("reference"), str)}


def _kind(name: Any) -> Kind | None:
    words = bare(name) if isinstance(name, str) else ""
    found = (kind for kind, starts in KINDS.items() if re.match(rf"(?:{starts})\b", words))
    return next(found, None)


def _figures(kind: Kind | None, home: dict[str, Any]) -> dict[str, Any]:
    """The facts that the map and the pages give under the same names."""
    area, rooms, bedrooms = map(home.get, ("surfaceInSquareMetres", "roomCount", "bedroomCount"))
    is_built = kind in (Kind.HOUSE, Kind.APARTMENT, Kind.BUILDING)
    is_studio = kind is Kind.APARTMENT and rooms == 1
    return {
        "price": home.get("salePrice"),
        "living_area": area if is_built else None,
        "land_area": home.get("landSurface") or (area if kind is Kind.LAND else None),
        # But for a studio, one room and no bedroom mean that nobody counted: there are
        # houses of one room and three bedrooms.
        "rooms": rooms if is_built and (is_studio or rooms != 1) else None,
        "bedrooms": bedrooms if is_built and (is_studio or bedrooms) else None,
    }


def _record(page: str, reference: str) -> dict[str, Any]:
    """The listing as the page hands it to its own scripts. Empty when it isn't there."""
    try:
        answers = dig(NuxtScript(page).state(), "data")
    except ValueError:
        return {}
    for answer in answers.values() if isinstance(answers, dict) else ():
        record = dig(answer, "data")
        if dig(record, "reference") == reference and "salePrice" in record:
            return record
    return {}


def _shown(page: str, reference: str) -> dict[str, Any]:
    """What anyone sees on the screen, under the names of the record.

    Neither the area nor the rooms: the kind isn't there, and a plot may have both. The map
    has already said the three of them.
    """
    soup = read_html(page.replace("</br>", "<br>"))  # else its lines run together

    def part(name: str) -> str:
        found = soup.select_one(f".trade-detail .trade-{name}")
        return plain(found.decode_contents()) if found else ""

    price, (town, _, code) = part("price"), part("location").partition(" (")
    if part("reference") != f"Ref. {reference}" or not price:
        raise SiteChangedError(CHANGED) from LookupError(f"nothing about {reference}")
    return {
        "title": part("title"),
        "description": part("description").removeprefix("Description\n"),
        "salePrice": price,
        "location": {"label": town, "code": code.removesuffix(")")},
        "picturesUrls": [one["src"] for one in soup.select(f'img[src*="/annonce/{reference}/"]')],
    }


def _title(record: dict[str, Any]) -> str:
    """Empty when it only repeats the kind, the town and the figures."""
    title, town = plain(record.get("title")), plain(dig(record, "location", "label"))
    words = set(bare(title).split()) - set(bare(town).split())
    return "" if all(map(MADE_UP.fullmatch, words)) else title


def _is_floor_of(floor: Any, floors: Any) -> bool:
    return isinstance(floor, int) and isinstance(floors, int) and 0 < floor <= floors
