"""Foncia, a property manager whose agencies also sell."""

import json
import re
from dataclasses import replace
from typing import Any

from bs4 import BeautifulSoup

from scout.core.errors import PageGoneError, SiteChangedError
from scout.core.listing import (
    Channel,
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
from scout.search.sources.structured import dig, dig_list, embedded_json, read_html
from scout.search.sources.text import facts, moment, number, plain

KINDS = {
    "maison": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "immeuble": Kind.BUILDING,
}
# One address in five ends the name of the town with its department, not its postcode.
ADDRESS = re.compile(
    r"https://fr\.foncia\.com/achat/([^/?#]+)-(\d{5}|\d\d|2[AaBb]|97\d)"
    rf"/({'|'.join(KINDS)})/(\w+)\.htm"  # « S_001378 » is a reference too
)
# How the page writes the characters of the data that it hands to its own scripts.
# The ampersand comes last: it also starts the others.
ESCAPES = (("&q;", '"'), ("&s;", "'"), ("&l;", "<"), ("&g;", ">"), ("&a;", "&"))


class Foncia(SitemapSource):
    info = SourceInfo(
        key="foncia",
        label="Foncia",
        home="https://fr.foncia.com",
        kinds=frozenset(KINDS.values()),
    )
    lists = ("https://fr.foncia.com/achat-annonce.xml",)

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        town, code, kind, reference = found.groups()
        return ListingDraft(
            source=self.info.key,
            external_id=reference,
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=KINDS[kind],
                city=town.replace("-", " "),
                postcode=code,  # a department is left out: it isn't a postcode
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:
            raise PageGoneError(GONE)
        soup = read_html(page.text)
        if soup.title and soup.title.get_text().strip().endswith("Bien indisponible"):
            raise PageGoneError(GONE)
        # What the site gives to search engines: the essential, but for the price.
        item = embedded_json(soup, "#seo-annonce-structured-data")
        address = dig(item, "address")
        if not isinstance(address, dict):
            raise SiteChangedError(CHANGED)
        record = _record(soup, lead.external_id)
        if not record:
            says_less(self.info, page)
        if record.get("status") not in (None, "active"):  # not seen yet: maybe a new word
            raise PageGoneError(GONE)

        kind, shown = lead.known.kind, soup.select_one("p.price-value")
        postcode, locality = address.get("postalCode"), dig(record, "localisation", "locality")
        area, size = record.get("surface"), dig(item, "floorSize", "value")
        if kind is Kind.LAND:  # the site repeats the area of a plot as an area to live in
            living, land = None, dig(area, "terrain") or dig(area, "totale") or size
        else:
            living, land = size, dig(area, "terrain")
        features = record.get("caracteristiques")
        floor, floors = dig(features, "etage", "number"), record.get("nbEtage")
        if floor is None:
            floor = item.get("floorLevel")
        fees = dig(record, "copro", "chargesMensuelles")
        photos = record.get("mediasCDN")
        return replace(
            lead,
            description=plain(item.get("description")),
            published_at=moment(record.get("datePublication")),
            facts=facts(
                Origin.FIELD,
                transaction=Transaction.SALE,
                kind=kind,
                # A box left empty says « false » too, under a text that says « mitoyenne ».
                detached=False if dig(features, "mitoyennete") is True else None,
                # The tag « Vendu loué » on the screen: the home is sold with its tenant.
                sale_forms=frozenset({SaleForm.TENANTED})
                if record.get("disponibilite") is False
                else None,
                city=address.get("addressLocality"),
                postcode=postcode,
                # The town the site files the listing under, when it is the same one.
                insee=dig(locality, "codeInsee")
                if postcode in dig_list(locality, "codePostal")
                else None,
                latitude=item.get("latitude"),
                longitude=item.get("longitude"),
                price=number(shown.get_text()) if shown else record.get("prixVente"),
                condo_fees=fees * 12 if isinstance(fees, int | float) else None,
                living_area=living,
                land_area=land,
                rooms=item.get("numberOfRooms"),
                bedrooms=record.get("nbChambre"),
                bathrooms=labels.total(record.get("nbSDB"), record.get("nbSDE")),
                # Only what is ticked. The site writes « Non » on its own, beside the garden
                # of houses whose description praises it.
                garden=_has(features, "jardin") or None,
                outdoor_spaces=labels.ticked(
                    {
                        OutdoorSpace.BALCONY: _has(features, "balcon"),
                        OutdoorSpace.TERRACE: _has(features, "terrasse"),
                    }
                ),
                pool=_has(features, "piscine") or None,
                # « parkingCollectif » tells of the building, not of a place that is sold.
                **labels.parking(
                    *(_spaces(features, name) for name in ("garage", "box", "parking"))
                ),
                storage_rooms=labels.ticked(
                    {
                        StorageRoom.CELLAR: _has(features, "cave"),
                        StorageRoom.ATTIC: _has(features, "grenier"),
                    }
                ),
                floor=floor,
                # For a house, the number of floors is not that of a building.
                top_floor=floor == floors
                if kind is Kind.APARTMENT
                and isinstance(floor, int)
                and isinstance(floors, int)
                and 0 <= floor <= floors
                and floors
                else None,
                lift=_has(features, "ascenseur") or None,
                energy_class=record.get("noteConsoEnergie"),  # « N » when not known
                ghg_class=record.get("noteEmissionGES"),
                heating=labels.heating(
                    dig(features, "modeChauffage"), dig(features, "typeChauffage")
                ),
                year_built=dig(features, "anneeConstruction") or item.get("yearBuilt"),
                # Only their number: the site refuses to show them outside its own pages.
                photo_count=len(photos) if isinstance(photos, list) else None,
                seller=Seller.PROFESSIONAL,
            ),
        )


def _record(soup: BeautifulSoup, reference: str) -> dict[str, Any]:
    """The listing as the page hands it to its own scripts: fuller, but it may change any day.

    Empty when it isn't there: what it alone says is then « non précisé ». The same data
    holds other listings, the similar ones: only the key of this reference will do.
    """
    script = soup.find("script", id="serverApp-state")
    text = script.get_text() if script else ""
    for written, meant in ESCAPES:
        text = text.replace(written, meant)
    try:
        state = json.loads(text, strict=False)
    except (ValueError, RecursionError):
        return {}
    wanted = re.compile(rf"/annonces/annonces/transaction/{reference}(?![\w/])")
    for key, answer in state.items() if isinstance(state, dict) else ():
        record = dig(answer, "body")
        if wanted.search(key) and str(dig(record, "reference")) == reference:
            return record
    return {}


def _has(features: Any, name: str) -> bool:
    return dig(features, name, "available") is True


def _spaces(features: Any, name: str) -> int | bool:
    """How many the home has. True when the box is ticked without a number."""
    held = dig(features, name, "number")
    return _has(features, name) and (held if isinstance(held, int) and held > 0 else True)
