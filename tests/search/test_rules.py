"""What Scout says of a listing: each criterion met, not met or not stated, and why."""

from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest

from scout.core.criteria import (
    CRITERIA,
    Between,
    Commune,
    Communes,
    Criterion,
    FloorRange,
    FromFloor,
    Level,
    NoneOf,
    OneOf,
    Place,
    Present,
    Search,
    Setting,
    Trip,
    WantedOrRefused,
    Within,
    Words,
    WorstClass,
)
from scout.core.geo import Towns, load_towns
from scout.core.listing import EnergyClass, Fact, Kind, Origin, PricePoint, Risk
from scout.core.market import Sales
from scout.core.public import Known
from scout.core.risks import Danger, Dangers
from scout.core.travel import address_of
from scout.core.verdict import Finding, Judgment, Outcome, Verdict, trip_key, trip_of
from scout.search.rules import judge
from tests.fakes import NANTES, START, a_listing, a_reach, a_search

NOW = START + timedelta(days=3)
SILENT = Search(name="Une recherche")
MET, NOT_MET, UNKNOWN = Finding.MET, Finding.NOT_MET, Finding.UNKNOWN
REQUIRED, WISHED, IGNORED = Level.REQUIRED, Level.WISHED, Level.IGNORED

CENTRE = Place("Nantes", 47.2316, -1.5483)
SAINT_HERBLAIN = Commune("44162", "Saint-Herblain", "44800")  # 6 km away
RIAILLE = Commune("44144", "Riaillé", "44440")  # it shares its postcode with four others
PARIS = Commune("75056", "Paris", "75001")
PARIS_20 = Commune("75120", "Paris 20e Arrondissement", "75020")
IN_PARIS_20 = Place("12 rue inventée 75020 Paris", 48.8646, 2.3984)
ON_THE_EDGE = Place("Port inventé", 47.2, -1.59, "44109")  # 5 km from the centre of Nantes

NOWHERE = {"insee": None, "city": None, "postcode": None}
FLAT = {"kind": "apartment"}
PLOT = {"kind": "land"}
UNCLEAR = {"options": {"description": "Une annonce qui ne dit rien de plus."}}
WORDLESS = {"options": {"description": ""}}
NOT_A_WORD = "L'annonce ne parle de rien de ce que vous excluez"
NOT_ENOUGH_SALES = "Trop peu de biens semblables vendus dans la commune en deux ans"
UNOPENED = {"options": {"opened_at": None}}
UNREADABLE = {
    "options": {"title": "", "description": "", "facts": (Fact("price", 1, Origin.ADDRESS),)}
}
"""Marked as opened, but nothing is known of it beyond its address."""


@pytest.fixture(scope="module")
def towns() -> Towns:
    return load_towns()


def one_of(*values: str) -> OneOf:
    return OneOf(frozenset(values))


def none_of(*values: str) -> NoneOf:
    return NoneOf(frozenset(values))


def seen_at(*prices: int) -> dict[str, Any]:
    points = tuple(PricePoint(price, START) for price in prices)
    return {"price": prices[-1], "options": {"prices": points}}


def flooded(here: bool | None) -> dict[str, Any]:
    """What Géorisques says of the flood in the town of the listing."""
    report = Dangers(asked={Risk.FLOOD: Danger("inondation", "exposition forte", here)})
    return {"public": Known(dangers={"44109": report})}


def sold(price: int, area: int | None = 100, *, count: int = 12) -> dict[str, Any]:
    """A house at this price, in a town where all the houses of 100 m² went for 300 000 €."""
    homes = {Kind.HOUSE: ((300_000, 100),) * count}
    sales = Sales(date(2024, 7, 1), date(2026, 6, 30), homes)
    return {"price": price, "living_area": area, "public": Known(sales={"44109": sales})}


def online(**options: Any) -> dict[str, Any]:
    return {"options": options}


def verdict(
    towns: Towns,
    *criteria: Criterion,
    texts: tuple[Fact, ...] = (),
    trips: tuple[Trip, ...] = (),
    public: Known | None = None,
    **facts: Any,
) -> Verdict:
    search = a_search(*criteria, trips=trips)
    return judge(search, a_listing(*texts, **facts), towns, NOW, public or Known())


def judgment(towns: Towns, key: str, setting: Setting, *texts: Fact, **facts: Any) -> Judgment:
    said = verdict(towns, Criterion(key, WISHED, setting), texts=texts, **facts)
    return next(one for one in said.judgments if one.key == key)


def plain(reason: str) -> str:
    return reason.replace("\u202f", " ")


# --- Every criterion ----------------------------------------------------------------


def about(key: str, setting: Setting, *cases: tuple[dict[str, Any], Finding, str]) -> list[Any]:
    """The facts of the listing, then what Scout must find and say."""
    return [
        pytest.param(key, setting, facts, finding, reason, id=f"{key}: {reason}")
        for facts, finding, reason in cases
    ]


CASES = [
    *about(
        "transaction",
        one_of("sale"),
        ({"transaction": "sale"}, MET, "Achat"),
        ({"transaction": "rent"}, NOT_MET, "Location, achat demandé"),
        ({}, UNKNOWN, "Achat ou location non précisé"),
    ),
    *about(
        "kind",
        one_of("house"),
        ({"kind": "house"}, MET, "Maison"),
        ({"kind": "apartment"}, NOT_MET, "Appartement, maison demandée"),
        ({"kind": None}, UNKNOWN, "Type de bien non précisé"),
    ),
    *about(
        "kind",
        one_of("land", "house"),
        ({"kind": "land"}, MET, "Terrain"),
        ({"kind": "other"}, NOT_MET, "Autre type de bien, maison ou terrain demandé"),
    ),
    *about(
        "newness",
        one_of("existing"),
        ({"newness": "existing"}, MET, "Ancien"),
        ({"newness": "new"}, NOT_MET, "Programme neuf, ancien demandé"),
        ({}, UNKNOWN, "Ancien ou neuf non précisé"),
        # Nobody writes that a house of 1987 is not new. A recent one may be either.
        ({"year_built": 2020}, MET, "Construction de 2020"),
        ({"year_built": 2021}, UNKNOWN, "Ancien ou neuf non précisé"),
        ({"year_built": 1987, "newness": "new"}, NOT_MET, "Programme neuf, ancien demandé"),
    ),
    *about(
        "newness",
        one_of("new"),
        ({"year_built": 1987}, NOT_MET, "Construction de 1987, programme neuf demandé"),
    ),
    *about(
        "condition",
        one_of("good", "renovated"),
        ({"condition": "good"}, MET, "Bon état"),
        ({"condition": "to_refresh"}, NOT_MET, "À rafraîchir, refait ou bon état demandé"),
        ({}, UNKNOWN, "État non précisé"),
    ),
    *about(
        "newness",
        one_of("existing", "new"),
        ({"newness": "new"}, MET, "Programme neuf"),
        ({}, MET, "Non précisé, mais tous les choix vous conviennent"),
    ),
    # A view is not something that every home has.
    *about("views", one_of("open", "not_overlooked"), ({}, UNKNOWN, "Vue non précisée")),
    *about(
        "sale_forms",
        none_of("life_annuity", "auction"),
        ({"sale_forms": []}, MET, "Vente classique"),
        # A field that says one thing leaves the others open.
        (
            {"sale_forms": ["tenanted"]} | WORDLESS,
            UNKNOWN,
            "Bien loué, viager ou enchères non précisées",
        ),
        ({"sale_forms": ["tenanted"]}, MET, NOT_A_WORD),
        ({"sale_forms": ["life_annuity"]}, NOT_MET, "Viager, que vous excluez"),
        ({"sale_forms": ["tenanted", "auction"]}, NOT_MET, "Enchères, que vous excluez"),
        # An ordinary sale goes without saying, but not when nothing is said at all.
        ({}, MET, NOT_A_WORD),
        (online(description="Appartement vendu loué."), MET, NOT_A_WORD),
        (
            online(description="Vente en viager occupé."),
            UNKNOWN,
            "Type de vente à vérifier, le texte dit :",
        ),
        (WORDLESS, UNKNOWN, "Type de vente non précisé"),
        # Claude has read the text, and has found nothing of the sort.
        (online(description="Au calme.", read_at=NOW), MET, NOT_A_WORD),
    ),
    *about(
        "cities",
        Communes((NANTES,)),
        ({}, MET, "Nantes"),
        ({"insee": None}, MET, "Nantes"),
        ({"insee": "44162"}, NOT_MET, "Saint-Herblain, hors des villes choisies"),
        (NOWHERE, UNKNOWN, "Commune non précisée"),
        (NOWHERE | {"city": "Le Cap Inventé"}, UNKNOWN, "Commune non reconnue : Le Cap Inventé"),
        (NOWHERE | {"postcode": "00000"}, UNKNOWN, "Commune non reconnue : 00000"),
        (
            {"insee": None, "postcode": "44800"},
            UNKNOWN,
            "Commune incertaine : Saint-Herblain ou Nantes",
        ),
    ),
    *about(
        "cities",
        Communes((RIAILLE,)),
        (
            NOWHERE | {"postcode": "44440"},
            UNKNOWN,
            "Commune incertaine : Joué-sur-Erdre, Pannecé, Riaillé…",
        ),
        (NOWHERE | {"city": "Riaillé", "postcode": "44440"}, MET, "Riaillé"),
    ),
    *about(
        "cities",
        Communes((Commune("93066", "Saint-Denis", "93200"),)),
        (NOWHERE | {"city": "Saint-Denis"}, UNKNOWN, "Commune incertaine : Saint-Denis"),
    ),
    *about(
        "cities",
        Communes((PARIS,)),
        ({"insee": "75120"}, MET, "Paris 20e Arrondissement"),
        ({"insee": "75056"}, MET, "Paris"),
    ),
    *about(
        "cities",
        Communes((PARIS_20,)),
        ({"insee": "75120"}, MET, "Paris 20e Arrondissement"),
        ({"insee": "75119"}, NOT_MET, "Paris 19e Arrondissement, hors des villes choisies"),
        ({"insee": "75056"}, UNKNOWN, "Paris, sans plus de précision"),
    ),
    *about(
        "radius",
        Within(CENTRE, 20),
        ({}, MET, "Environ 1 km depuis Nantes pour 20 km au maximum"),
        ({"insee": "44162"}, MET, "Environ 6 km depuis Nantes pour 20 km au maximum"),
        ({"insee": "44184"}, NOT_MET, "Environ 52 km depuis Nantes, 20 km au maximum"),
        # The position counts, not the town that the listing names.
        (
            {"latitude": 47.2316, "longitude": -2.5483},
            NOT_MET,
            "Environ 76 km depuis Nantes, 20 km au maximum",
        ),
        (
            {"insee": "44184", "latitude": 47.2316, "longitude": -1.5483},
            MET,
            "Environ 1 km depuis Nantes pour 20 km au maximum",
        ),
        ({"latitude": 0.0}, MET, "Environ 1 km depuis Nantes pour 20 km au maximum"),
        ({"longitude": 0.0}, MET, "Environ 1 km depuis Nantes pour 20 km au maximum"),
        # Five possible towns, all outside: the nearest one speaks.
        (
            NOWHERE | {"postcode": "44440"},
            NOT_MET,
            "Environ 32 km depuis Nantes, 20 km au maximum",
        ),
        # Two possible towns, both inside: the farthest one speaks.
        (
            {"insee": None, "postcode": "44800"},
            MET,
            "Environ 6 km depuis Nantes pour 20 km au maximum",
        ),
        (NOWHERE, UNKNOWN, "Commune non précisée"),
    ),
    *about(
        "radius",
        Within(CENTRE, 3),
        (
            {"insee": None, "postcode": "44800"},
            UNKNOWN,
            "Commune incertaine : Saint-Herblain ou Nantes",
        ),
    ),
    *about(
        "radius",
        Within(IN_PARIS_20, 2),
        (
            {"insee": "75120"},
            MET,
            "Environ 1 km depuis 12 rue inventée 75020 Paris pour 2 km au maximum",
        ),
        ({"insee": "75056"}, UNKNOWN, "Paris, sans plus de précision"),
        (
            {"insee": "75115"},
            NOT_MET,
            "Environ 8 km depuis 12 rue inventée 75020 Paris, 2 km au maximum",
        ),
    ),
    *about(
        "radius",
        Within(IN_PARIS_20, 0.5),
        (
            {"insee": "75120"},
            MET,
            "Environ 0,5 km depuis 12 rue inventée 75020 Paris pour 0,5 km au maximum",
        ),
    ),
    # A home that only names the town of the address may be next to it, or at the other end.
    *about(
        "radius",
        Within(ON_THE_EDGE, 2),
        ({}, UNKNOWN, "Nantes, sans plus de précision"),
        ({"insee": "44162"}, NOT_MET, "Environ 4 km depuis Port inventé, 2 km au maximum"),
        (
            {"latitude": 47.201, "longitude": -1.58},
            MET,
            "Environ 1 km depuis Port inventé pour 2 km au maximum",
        ),
        (
            {"latitude": 47.25, "longitude": -1.55},
            NOT_MET,
            "Environ 6 km depuis Port inventé, 2 km au maximum",
        ),
        (
            {"insee": None, "postcode": "44800"},
            UNKNOWN,
            "Commune incertaine : Saint-Herblain ou Nantes",
        ),
    ),
    *about("radius", Within(ON_THE_EDGE, 0.5), ({}, UNKNOWN, "Nantes, sans plus de précision")),
    *about(
        "radius",
        Within(Place("Au large", 47.0, -4.5), 5),  # in no town at all
        ({}, NOT_MET, "Environ 224 km depuis Au large, 5 km au maximum"),
    ),
    *about(
        "radius",
        Within(ON_THE_EDGE, 5),
        ({}, MET, "Environ 5 km depuis Port inventé pour 5 km au maximum"),
    ),
    *about(
        "excluded_cities",
        Communes((SAINT_HERBLAIN, PARIS_20)),
        ({}, MET, "Nantes, hors des communes exclues"),
        ({"insee": "44162"}, NOT_MET, "Saint-Herblain, que vous excluez"),
        ({"insee": "75056"}, UNKNOWN, "Paris, sans plus de précision"),
        (NOWHERE, UNKNOWN, "Commune non précisée"),
    ),
    *about(
        "price",
        Between(maximum=350_000),
        ({"price": 340_000}, MET, "340 000 € pour 350 000 € au maximum"),
        ({"price": 350_000}, MET, "350 000 € pour 350 000 € au maximum"),
        ({"price": 350_001}, NOT_MET, "350 001 €, au-dessus de 350 000 €"),
        ({}, UNKNOWN, "Prix non précisé"),
    ),
    *about(
        "price",
        Between(200_000, 350_000),
        ({"price": 200_000}, MET, "200 000 €, entre 200 000 € et 350 000 €"),
        ({"price": 199_999}, NOT_MET, "199 999 €, en dessous de 200 000 €"),
    ),
    *about(
        "price",
        Between(minimum=200_000),
        ({"price": 210_000}, MET, "210 000 € pour 200 000 € au minimum"),
    ),
    *about(
        "price_per_m2",
        Between(maximum=4_000),
        ({"price": 350_000, "living_area": 100}, MET, "3 500 €/m² pour 4 000 €/m² au maximum"),
        ({"price": 400_000, "living_area": 100}, MET, "4 000 €/m² pour 4 000 €/m² au maximum"),
        ({"price": 400_040, "living_area": 100}, NOT_MET, "4 000,4 €/m², au-dessus de 4 000 €/m²"),
        ({"price": 350_000}, UNKNOWN, "Prix au m² non précisé"),
        ({"living_area": 100}, UNKNOWN, "Prix au m² non précisé"),
        ({"price": 350_000, "living_area": 0}, UNKNOWN, "Prix au m² non précisé"),
        # The land only counts for a plot.
        ({"price": 350_000, "land_area": 500}, UNKNOWN, "Prix au m² non précisé"),
    ),
    *about(
        "price_per_m2",
        Between(maximum=200),
        (
            PLOT | {"price": 75_000, "land_area": 500},
            MET,
            "150 €/m² pour 200 €/m² au maximum",
        ),
        (
            PLOT | {"price": 75_000, "land_area": 500, "living_area": 100},
            NOT_MET,
            "750 €/m², au-dessus de 200 €/m²",
        ),
    ),
    *about(
        "price_drop",
        Present(),
        (seen_at(372_000, 350_000), MET, "Prix passé de 372 000 € à 350 000 €"),
        (seen_at(350_000, 372_000), NOT_MET, "Pas de baisse de prix"),
        (seen_at(350_000, 350_000), NOT_MET, "Pas de baisse de prix"),
        # Only the last change counts.
        (seen_at(380_000, 350_000, 372_000), NOT_MET, "Pas de baisse de prix"),
        (seen_at(350_000), NOT_MET, "Pas de baisse de prix"),
        ({"price": 350_000}, NOT_MET, "Pas de baisse de prix"),
        ({}, UNKNOWN, "Prix non précisé"),
    ),
    *about(
        "condo_fees",
        Between(maximum=1_800),
        (FLAT | {"condo_fees": 1_800}, MET, "1 800 € par an pour 1 800 € au maximum"),
        (FLAT | {"condo_fees": 0}, MET, "0 € par an pour 1 800 € au maximum"),
        (FLAT | {"condo_fees": 2_400}, NOT_MET, "2 400 € par an, au-dessus de 1 800 €"),
        (FLAT, UNKNOWN, "Charges de copropriété non précisées"),
        ({"kind": None}, UNKNOWN, "Charges de copropriété non précisées"),
        ({"kind": "house"}, MET, "Aucune charge de copropriété annoncée"),
        (PLOT, MET, "Aucune charge de copropriété annoncée"),
        ({"kind": "building"}, MET, "Aucune charge de copropriété annoncée"),
        ({"kind": "house", "condo_fees": 2_400}, NOT_MET, "2 400 € par an, au-dessus de 1 800 €"),
    ),
    *about(
        "living_area",
        Between(80),
        ({"living_area": 92}, MET, "92 m² pour 80 m² demandés"),
        ({"living_area": 80}, MET, "80 m² pour 80 m² demandés"),
        ({"living_area": 79.99}, NOT_MET, "79,99 m², 80 m² demandés au minimum"),
        ({}, UNKNOWN, "Surface habitable non précisée"),
    ),
    *about(
        "living_area",
        Between(80, 120),
        ({"living_area": 92}, MET, "92 m², entre 80 m² et 120 m²"),
        ({"living_area": 120}, MET, "120 m², entre 80 m² et 120 m²"),
        ({"living_area": 72}, NOT_MET, "72 m², 80 m² demandés au minimum"),
        ({"living_area": 150}, NOT_MET, "150 m², 120 m² demandés au maximum"),
    ),
    *about(
        "land_area",
        Between(maximum=1_000),
        ({"land_area": 1_000}, MET, "Terrain de 1 000 m² pour 1 000 m² au maximum"),
        ({"land_area": 1_200}, NOT_MET, "Terrain de 1 200 m², 1 000 m² demandés au maximum"),
        (PLOT | {"land_area": 1_200}, NOT_MET, "Terrain de 1 200 m², 1 000 m² demandés au maximum"),
        ({}, UNKNOWN, "Surface du terrain non précisée"),
    ),
    *about(
        "rooms",
        Between(5),
        ({"rooms": 6}, MET, "6 pièces pour 5 demandées"),
        ({"rooms": 5}, MET, "5 pièces pour 5 demandées"),
        ({"rooms": 4}, NOT_MET, "4 pièces, 5 demandées au minimum"),
        ({"rooms": 4, "bedrooms": 4}, MET, "4 chambres, soit 5 pièces au moins"),
        ({"bedrooms": 4}, MET, "4 chambres, soit 5 pièces au moins"),
        ({"bedrooms": 3}, UNKNOWN, "Nombre de pièces non précisé"),
        ({}, UNKNOWN, "Nombre de pièces non précisé"),
    ),
    *about("rooms", Between(1), ({"bedrooms": 0}, UNKNOWN, "Nombre de pièces non précisé")),
    *about(
        "rooms",
        Between(3, 3),
        ({"rooms": 3}, MET, "3 pièces pour 3 demandées"),
        ({"rooms": 4}, NOT_MET, "4 pièces, 3 demandées au maximum"),
        ({"bedrooms": 2}, UNKNOWN, "Nombre de pièces non précisé"),
    ),
    *about(
        "bedrooms",
        Between(1),
        ({"bedrooms": 2}, MET, "2 chambres pour 1 demandée"),
        ({"bedrooms": 1}, MET, "1 chambre pour 1 demandée"),
        ({"bedrooms": 0}, NOT_MET, "Aucune chambre, 1 demandée au minimum"),
        ({}, UNKNOWN, "Nombre de chambres non précisé"),
    ),
    *about(
        "bedrooms",
        Between(maximum=2),
        ({"bedrooms": 0}, MET, "Aucune chambre pour 2 au maximum"),
        ({"bedrooms": 3}, NOT_MET, "3 chambres, 2 demandées au maximum"),
    ),
    *about("bedrooms", Between(0), ({"bedrooms": 0}, MET, "Aucune chambre")),
    *about(
        "bathrooms",
        Between(2),
        ({"bathrooms": 2}, MET, "2 salles de bain ou d'eau pour 2 demandées"),
        ({"bathrooms": 1}, NOT_MET, "1 salle de bain ou d'eau, 2 demandées au minimum"),
        ({}, UNKNOWN, "Nombre de salles de bain ou d'eau non précisé"),
    ),
    *about(
        "detached",
        Present(),
        ({"detached": True}, MET, "Maison individuelle"),
        ({"detached": False}, NOT_MET, "Maison mitoyenne"),
        ({}, UNKNOWN, "Mitoyenneté non précisée"),
        ({"kind": "apartment"}, MET, "Ne concerne pas les appartements"),
        ({"kind": "building"}, MET, "Ne concerne pas les immeubles"),
    ),
    *about(
        "single_level",
        Present(),
        ({"single_level": True}, MET, "Plain-pied ou chambre au rez-de-chaussée"),
        ({"single_level": False}, NOT_MET, "Ni plain-pied, ni chambre au rez-de-chaussée"),
        ({}, UNKNOWN, "Plain-pied ou chambre au rez-de-chaussée non précisé"),
    ),
    *about(
        "garden",
        Present(),
        ({"garden": True}, MET, "Jardin"),
        ({"garden_area": 350}, MET, "Jardin de 350 m²"),
        ({"land_area": 500}, MET, "Terrain de 500 m²"),
        ({"garden": False, "garden_area": 50}, MET, "Jardin de 50 m²"),
        ({"garden": False}, NOT_MET, "Pas de jardin"),
        ({"garden": False, "land_area": 500}, NOT_MET, "Pas de jardin"),
        (UNCLEAR, UNKNOWN, "Jardin non précisé"),
        (UNCLEAR | {"land_area": 0}, UNKNOWN, "Jardin non précisé"),
        # The land of a building isn't the garden of its flats.
        (UNCLEAR | FLAT | {"land_area": 500}, UNKNOWN, "Jardin non précisé"),
        (UNCLEAR | {"garden_area": 0}, UNKNOWN, "Jardin non précisé"),
        # « Maison de ville avec jardin »: only a reader can tell what it means.
        ({}, UNKNOWN, "Jardin à vérifier, le texte dit :"),
    ),
    *about(
        "garden",
        Present(300),
        ({"garden_area": 300}, MET, "Jardin de 300 m² pour 300 m² demandés"),
        ({"garden_area": 299}, NOT_MET, "Jardin de 299 m², 300 m² demandés au minimum"),
        ({"garden": False}, NOT_MET, "Pas de jardin"),
        ({"garden": True}, UNKNOWN, "Jardin, surface non précisée"),
        (
            {"garden": True, "land_area": 500},
            UNKNOWN,
            "Terrain de 500 m², surface du jardin non précisée",
        ),
        # Once the house is taken off, as much is left, or maybe not.
        (
            {"land_area": 400, "living_area": 100},
            MET,
            "Terrain de 400 m² pour un jardin de 300 m² demandé",
        ),
        (
            {"land_area": 399, "living_area": 100},
            UNKNOWN,
            "Terrain de 399 m², surface du jardin non précisée",
        ),
        (
            {"land_area": 299},
            NOT_MET,
            "Terrain de 299 m², jardin de 300 m² demandé au minimum",
        ),
    ),
    *about(
        "outdoor_spaces",
        Present(),
        ({"outdoor_spaces": ["terrace", "balcony"]}, MET, "Balcon et terrasse"),
        ({"outdoor_spaces": []}, NOT_MET, "Ni balcon, ni terrasse, ni loggia"),
        ({}, UNKNOWN, "Balcon, terrasse ou loggia non précisé"),
    ),
    *about(
        "pool",
        WantedOrRefused(True),
        ({"pool": True}, MET, "Piscine"),
        ({"pool": False}, NOT_MET, "Pas de piscine"),
        ({}, UNKNOWN, "Piscine non précisée"),
    ),
    *about(
        "pool",
        WantedOrRefused(False),
        ({"pool": False}, MET, "Pas de piscine"),
        ({"pool": True}, NOT_MET, "Piscine, que vous refusez"),
    ),
    *about(
        "orientations",
        one_of("south", "west"),
        ({"orientations": ["north", "south"]}, MET, "Exposition nord et sud"),
        ({"orientations": ["north"]}, NOT_MET, "Exposition nord, sud ou ouest demandé"),
        ({"orientations": []}, NOT_MET, "Pas d'exposition particulière, sud ou ouest demandé"),
        ({}, UNKNOWN, "Exposition non précisée"),
    ),
    *about(
        "views",
        one_of("open"),
        ({"views": ["open", "not_overlooked"]}, MET, "Vue dégagée et vue sans vis-à-vis"),
        ({"views": ["not_overlooked"]}, UNKNOWN, "Vue sans vis-à-vis, vue dégagée non précisée"),
        ({"views": []}, NOT_MET, "Pas de vue particulière, vue dégagée demandée"),
        ({}, UNKNOWN, "Vue non précisée"),
    ),
    *about(
        "parking",
        Present(),
        ({"parking_spaces": 1}, MET, "1 place de stationnement"),
        ({"parking_spaces": 0}, NOT_MET, "Aucune place de stationnement"),
        ({"parking": True}, MET, "Stationnement"),
        ({"parking": True, "parking_spaces": 0}, MET, "Stationnement"),
        ({"parking": True, "parking_spaces": 2}, MET, "2 places de stationnement"),
        ({"parking": False}, NOT_MET, "Pas de stationnement"),
        ({}, UNKNOWN, "Stationnement non précisé"),
    ),
    *about(
        "parking",
        Present(1),
        ({"parking": True}, MET, "Stationnement"),
    ),
    *about(
        "parking",
        Present(2),
        ({"parking_spaces": 2}, MET, "2 places de stationnement pour 2 demandées"),
        ({"parking_spaces": 1}, NOT_MET, "1 place de stationnement, 2 demandées au minimum"),
        ({"parking": True}, UNKNOWN, "Stationnement, nombre de places non précisé"),
        (
            {"parking": True, "parking_spaces": 1},
            NOT_MET,
            "1 place de stationnement, 2 demandées au minimum",
        ),
    ),
    *about(
        "storage_rooms",
        Present(),
        ({"storage_rooms": ["cellar"]}, MET, "Cave"),
        ({"storage_rooms": []}, NOT_MET, "Ni cave, ni sous-sol, ni grenier"),
        ({}, UNKNOWN, "Cave, sous-sol ou grenier non précisé"),
    ),
    *about(
        "floor",
        FloorRange(2, 4),
        (FLAT | {"floor": 2}, MET, "2e étage, entre le 2e et le 4e"),
        (FLAT | {"floor": 4, "top_floor": True}, MET, "4e et dernier étage, entre le 2e et le 4e"),
        (FLAT | {"floor": 1}, NOT_MET, "1er étage, 2e demandé au minimum"),
        (FLAT | {"floor": 5}, NOT_MET, "5e étage, 4e demandé au maximum"),
        (FLAT, UNKNOWN, "Étage non précisé"),
        (FLAT | {"top_floor": True}, UNKNOWN, "Dernier étage, sans dire lequel"),
        (FLAT | {"top_floor": False}, UNKNOWN, "Étage non précisé"),
    ),
    *about(
        "floor",
        FloorRange(not_ground_floor=True),
        (FLAT | {"floor": 1}, MET, "1er étage"),
        (FLAT | {"floor": 0}, NOT_MET, "Rez-de-chaussée, étage demandé"),
        (FLAT | {"floor": -1}, NOT_MET, "Sous-sol, étage demandé"),
        (FLAT | {"top_floor": True}, UNKNOWN, "Dernier étage, sans dire lequel"),
    ),
    *about(
        "floor",
        FloorRange(top_floor=True),
        (FLAT | {"floor": 5, "top_floor": True}, MET, "5e et dernier étage"),
        (FLAT | {"floor": 0, "top_floor": True}, MET, "Rez-de-chaussée"),
        (FLAT | {"top_floor": True}, MET, "Dernier étage"),
        (FLAT | {"floor": 2, "top_floor": False}, NOT_MET, "2e étage, dernier étage demandé"),
        (FLAT | {"top_floor": False}, NOT_MET, "Pas au dernier étage"),
        (FLAT | {"floor": 2}, UNKNOWN, "2e étage, sans dire si c'est le dernier"),
    ),
    *about(
        "floor",
        FloorRange(minimum=3, top_floor=True),
        (FLAT | {"floor": 5, "top_floor": True}, MET, "5e et dernier étage pour 3e au minimum"),
        # Too low, whether it is the last one or not.
        (FLAT | {"floor": 2}, NOT_MET, "2e étage, 3e demandé au minimum"),
        (FLAT | {"top_floor": True}, UNKNOWN, "Dernier étage, sans dire lequel"),
        (FLAT | {"top_floor": False}, NOT_MET, "Pas au dernier étage"),
    ),
    *about(
        "lift",
        FromFloor(3),
        (FLAT | {"lift": True}, MET, "Ascenseur"),
        (
            FLAT | {"floor": 2, "lift": False},
            MET,
            "2e étage sans ascenseur, demandé à partir du 3e",
        ),
        (FLAT | {"floor": 2}, MET, "2e étage, ascenseur demandé à partir du 3e"),
        (
            FLAT | {"floor": 3, "lift": False},
            NOT_MET,
            "3e étage sans ascenseur, demandé à partir du 3e",
        ),
        (FLAT | {"floor": 3}, UNKNOWN, "3e étage, ascenseur non précisé"),
        (FLAT | {"lift": False}, UNKNOWN, "Pas d'ascenseur, étage non précisé"),
        (FLAT, UNKNOWN, "Ascenseur non précisé"),
    ),
    *about("lift", FromFloor(0), (FLAT | {"lift": False}, NOT_MET, "Pas d'ascenseur")),
    *about(
        "energy_class",
        WorstClass(EnergyClass.D),
        ({"energy_class": "C"}, MET, "DPE C, mieux que le D demandé"),
        ({"energy_class": "D"}, MET, "DPE D, comme demandé"),
        ({"energy_class": "E"}, NOT_MET, "DPE E, moins bien que le D demandé"),
        ({}, UNKNOWN, "DPE non précisé"),
    ),
    *about(
        "ghg_class",
        WorstClass(EnergyClass.B),
        ({"ghg_class": "A"}, MET, "GES A, mieux que le B demandé"),
        ({"ghg_class": "C"}, NOT_MET, "GES C, moins bien que le B demandé"),
        ({}, UNKNOWN, "GES non précisé"),
    ),
    *about(
        "heating",
        one_of("gas", "heat_pump"),
        ({"heating": ["wood", "gas"]}, MET, "Chauffage gaz et bois"),
        (
            {"heating": ["electric"]},
            NOT_MET,
            "Chauffage électrique, gaz ou pompe à chaleur demandée",
        ),
        (
            {"heating": ["other"]},
            NOT_MET,
            "Chauffage d'un autre type, gaz ou pompe à chaleur demandée",
        ),
        ({"heating": []}, NOT_MET, "Pas de chauffage, gaz ou pompe à chaleur demandée"),
        ({}, UNKNOWN, "Chauffage non précisé"),
        # Shared by the building: that says nothing of its energy, nor the reverse.
        ({"heating": ["collective"]}, UNKNOWN, "Chauffage collectif, énergie non précisée"),
        ({"heating": ["gas", "collective"]}, MET, "Chauffage gaz et collectif"),
        (
            {"heating": ["electric", "collective"]},
            NOT_MET,
            "Chauffage électrique et collectif, gaz ou pompe à chaleur demandée",
        ),
    ),
    *about(
        "heating",
        one_of("collective"),
        ({"heating": ["collective"]}, MET, "Chauffage collectif"),
        ({"heating": ["gas"]}, UNKNOWN, "Chauffage gaz, sans dire s'il est collectif"),
        ({"heating": []}, NOT_MET, "Pas de chauffage, collectif demandé"),
    ),
    *about(
        "year_built",
        Between(1950),
        ({"year_built": 1950}, MET, "Construction de 1950 pour 1950 au plus tôt"),
        ({"year_built": 1930}, NOT_MET, "Construction de 1930, avant 1950"),
        ({}, UNKNOWN, "Année de construction non précisée"),
    ),
    *about(
        "year_built",
        Between(maximum=2000),
        ({"year_built": 1975}, MET, "Construction de 1975 pour 2000 au plus tard"),
        ({"year_built": 2010}, NOT_MET, "Construction de 2010, après 2000"),
    ),
    *about(
        "seller",
        one_of("private"),
        ({"seller": "private"}, MET, "Vendeur particulier"),
        ({"seller": "professional"}, NOT_MET, "Vendeur professionnel, particulier demandé"),
        ({}, UNKNOWN, "Vendeur non précisé"),
    ),
    *about(
        "words",
        Words(required=("jardin", "Maison de ville")),
        ({}, MET, "Contient « jardin » et « Maison de ville »"),
        (UNOPENED, UNKNOWN, "Texte de l'annonce non lu"),
    ),
    *about(
        "words",
        Words(required=("véranda", "jardin", "cheminée"), forbidden=("viager",)),
        ({}, NOT_MET, "Ne contient pas « véranda » ni « cheminée », mots obligatoires"),
        (
            online(description="Jardin, véranda."),
            NOT_MET,
            "Ne contient pas « cheminée », mot obligatoire",
        ),
    ),
    *about(
        "words",
        Words(forbidden=("viager", "lotissement")),
        ({}, MET, "Aucun mot interdit"),
        (online(title="Viager occupé"), NOT_MET, "Contient « viager », mot interdit"),
        (
            online(description="Viager, dans un lotissement."),
            NOT_MET,
            "Contient « viager » et « lotissement », mots interdits",
        ),
    ),
    *about(
        "words",
        Words(required=("jardin",), forbidden=("viager",)),
        ({}, MET, "Contient « jardin », aucun mot interdit"),
        # The page was read, but maybe Scout failed to find its description.
        (online(title="", description=""), UNKNOWN, "Texte de l'annonce non lu"),
        # A forbidden word is worse than a missing one.
        (online(description="Viager."), NOT_MET, "Contient « viager », mot interdit"),
    ),
    *about(
        "with_photos",
        Present(),
        (online(photos=("https://agence.example/1.jpg",)), MET, "1 photo"),
        ({"photo_count": 12}, MET, "12 photos"),
        ({}, NOT_MET, "Aucune photo"),
        ({"photo_count": 0}, NOT_MET, "Aucune photo"),
        (UNOPENED, UNKNOWN, "Photos non précisées"),
        (UNOPENED | {"photo_count": 12}, MET, "12 photos"),
        (UNREADABLE, UNKNOWN, "Photos non précisées"),
    ),
    *about(
        "age",
        Between(maximum=7),
        ({}, MET, "En ligne depuis 3 jours pour 7 au maximum"),
        (
            online(published_at=NOW - timedelta(days=7)),
            MET,
            "En ligne depuis 7 jours pour 7 au maximum",
        ),
        (
            online(published_at=NOW - timedelta(days=8)),
            NOT_MET,
            "En ligne depuis 8 jours, 7 au maximum",
        ),
        (
            online(published_at=NOW - timedelta(days=1), starting_stock=True),
            MET,
            "En ligne depuis 1 jour pour 7 au maximum",
        ),
        # The clock of a site may be ahead.
        (
            online(published_at=NOW + timedelta(days=2)),
            MET,
            "En ligne depuis moins d'un jour pour 7 au maximum",
        ),
        (online(starting_stock=True), UNKNOWN, "Date de publication non précisée"),
        (
            online(starting_stock=True, first_seen_at=NOW - timedelta(days=7)),
            UNKNOWN,
            "Date de publication non précisée",
        ),
        (
            online(starting_stock=True, first_seen_at=NOW - timedelta(days=12)),
            NOT_MET,
            "En ligne depuis au moins 12 jours, 7 au maximum",
        ),
    ),
    *about(
        "risks",
        none_of("flood"),
        (flooded(here=False), MET, "Aucun de ceux que vous excluez"),
        (flooded(here=True), NOT_MET, "Inondation (exposition forte), que vous excluez"),
        (
            flooded(here=None),
            UNKNOWN,
            "Inondation (exposition forte), à vérifier à l'adresse exacte",
        ),
        ({}, UNKNOWN, "Risques pas encore demandés à l'État"),
        (NOWHERE | flooded(here=True), UNKNOWN, "Commune non précisée"),
    ),
    # Silence about one of them proves nothing about it.
    *about(
        "risks",
        none_of("flood", "clay"),
        (flooded(here=False), UNKNOWN, "L'État n'en dit rien à cet endroit"),
        (flooded(here=True), NOT_MET, "Inondation (exposition forte), que vous excluez"),
    ),
    *about(
        "market_gap",
        Between(maximum=10),
        (sold(300_000), MET, "Au prix des ventes récentes"),
        (sold(330_000), MET, "10 % de plus que les ventes récentes, 10 % au maximum"),
        (sold(270_000), MET, "10 % de moins que les ventes récentes"),
        (sold(345_000), NOT_MET, "15 % de plus que les ventes récentes, 10 % au maximum"),
        (sold(330_300), NOT_MET, "10,1 % de plus que les ventes récentes, 10 % au maximum"),
        (sold(300_000, None), UNKNOWN, "Surface habitable non précisée"),
        (sold(300_000, 300), UNKNOWN, NOT_ENOUGH_SALES),
        (sold(300_000, count=9), UNKNOWN, NOT_ENOUGH_SALES),
        (
            {"price": 300_000, "living_area": 100},
            UNKNOWN,
            "Scout n'a pas encore demandé les ventes de cette commune",
        ),
    ),
]

SETTINGS = {case.values[0]: case.values[1] for case in CASES}
"""One valid setting for each criterion that leaves a judgment."""


@pytest.mark.parametrize(("key", "setting", "facts", "finding", "reason"), CASES)
def test_what_scout_finds_and_says(towns, key, setting, facts, finding, reason):
    said = judgment(towns, key, setting, **facts)
    assert (said.finding, plain(said.reason)) == (finding, reason)
    assert reason[0] == reason[0].upper()
    assert not reason.endswith(".")


def test_every_criterion_can_be_met_not_met_and_not_stated():
    """A criterion added to the list needs its rule, and its three cases above."""
    judged = CRITERIA.keys() - {"price_margin"}
    tested = {(case.values[0], case.values[3]) for case in CASES}
    assert tested == {(key, finding) for key in judged for finding in Finding}


def test_a_figure_never_leaves_its_unit(towns):
    price = judgment(towns, "price", Between(maximum=350_000), price=340_000)
    assert price.reason == "340\u202f000\u202f€ pour 350\u202f000\u202f€ au maximum"
    area = judgment(towns, "living_area", Between(80), living_area=92)
    assert area.reason == "92\u202fm² pour 80\u202fm² demandés"


# --- General rules ------------------------------------------------------------------


def keys(said: Verdict) -> list[str]:
    return [one.key for one in said.judgments]


def test_each_criterion_leaves_one_judgment_in_the_order_of_the_list(towns):
    """``price_margin`` is part of the price, and says nothing by itself."""
    margin = Criterion("price_margin", WISHED, Between(maximum=5))
    wished = [Criterion(key, WISHED, setting) for key, setting in SETTINGS.items()]
    said = verdict(towns, margin, *reversed(wished))
    assert keys(said) == [key for key in CRITERIA if key != "price_margin"]
    assert {one.level for one in said.judgments} == {WISHED}


def test_an_ignored_criterion_leaves_no_judgment(towns):
    ignored = [Criterion(key, IGNORED, setting) for key, setting in SETTINGS.items()]
    kept = Criterion("rooms", REQUIRED, Between(5))
    assert keys(verdict(towns, *ignored, kept)) == ["rooms"]


@pytest.mark.parametrize("key", ["risks", "market_gap"])
def test_what_nobody_was_asked_yet_discards_nothing(towns, key):
    """The listing says all that it will ever say, and the user is strict about it."""
    known = {"price": 300_000, "living_area": 100, "options": {"read_at": NOW}}
    strict = Criterion(key, REQUIRED, SETTINGS[key], strict=True)
    said = verdict(towns, strict, **known)
    (one,) = (one for one in said.judgments if one.key == key)
    assert (one.finding, one.strict) == (UNKNOWN, False)
    assert "pas encore demandé" in one.reason
    assert said.outcome is Outcome.TO_CHECK


def test_what_nobody_will_ever_tell_discards_when_the_user_is_strict(towns):
    few = sold(300_000, count=3) | {"options": {"read_at": NOW}}
    strict = Criterion("market_gap", REQUIRED, Between(maximum=10), strict=True)
    assert verdict(towns, strict, **few).outcome is Outcome.DISCARDED


# --- The trips ------------------------------------------------------------------------

WORK = Trip("Travail", CENTRE, minutes=30, level=REQUIRED)


def there(*trips: Trip, speed: float = 0.001) -> Known:
    """The IGN has answered: 0.001° a minute, some hundred metres."""
    return Known(reaches={address_of(trip): a_reach(trip.to, speed) for trip in trips})


def trip_judgment(towns: Towns, trip: Trip, public: Known, **facts: Any) -> Judgment:
    said = verdict(towns, trips=(trip,), public=public, **facts)
    return next(one for one in said.judgments if one.key == trip_key(trip.name))


EXACT = {"latitude": 47.23456, "longitude": -1.54321}  # 0.005° away from ``CENTRE``
FAR = {"latitude": 47.27156, "longitude": -1.54321}  # 0.04° away
BLURRED = {"latitude": 47.26, "longitude": -1.55}  # two decimals: within a kilometre, or so


@pytest.mark.parametrize(
    ("facts", "finding", "reason"),
    [
        (EXACT, MET, "Travail : 10 min en voiture, pour 30 min au maximum"),
        (FAR, NOT_MET, "Travail : 40 min en voiture, 30 min au maximum"),
        (
            BLURRED,
            UNKNOWN,
            "Travail : environ 30 min en voiture, trop près de 30 min pour trancher sans l'adresse"
            " exacte",
        ),
        (
            {},
            MET,
            "Travail : environ 15 min en voiture, pour 30 min au maximum",
        ),  # the centre of its town
        (NOWHERE, UNKNOWN, "Commune non précisée"),
    ],
)
def test_a_trip_is_held_against_its_limit(towns, facts, finding, reason):
    said = trip_judgment(towns, WORK, there(WORK), **facts)
    assert (said.finding, said.reason.replace("\u00a0", " ")) == (finding, reason)
    assert said.level is REQUIRED


def test_a_home_too_far_from_work_is_discarded(towns):
    assert verdict(towns, trips=(WORK,), public=there(WORK), price=300_000, **FAR).outcome is (
        Outcome.DISCARDED
    )
    hoped = replace(WORK, level=WISHED)
    assert verdict(towns, trips=(hoped,), public=there(WORK), price=300_000, **FAR).outcome is (
        Outcome.KEPT
    )


def test_a_trip_that_is_only_shown_is_not_judged(towns):
    shown = Trip("Parents", CENTRE)
    assert [trip_of(key) for key in keys(verdict(towns, trips=(shown,), public=there(shown)))] == (
        [None] * 3
    )


def test_a_trip_that_the_ign_has_not_measured_yet_discards_nothing(towns):
    strict = replace(WORK, strict=True)
    known = {"price": 300_000, "options": {"read_at": NOW}}
    said = verdict(towns, trips=(strict,), **known)
    (one,) = (one for one in said.judgments if trip_of(one.key))
    assert (one.finding, one.strict) == (UNKNOWN, False)
    assert one.reason == "Temps de trajet pas encore connu"
    assert said.outcome is Outcome.TO_CHECK


def test_a_page_that_nobody_has_opened_is_not_blamed_for_its_town(towns):
    strict, nowhere = replace(WORK, strict=True), {"city": None, "postcode": None, "insee": None}
    for opened, blamed in ((None, False), (NOW, True)):
        options = {"options": {"opened_at": opened}}
        said = trip_judgment(towns, strict, there(strict), **nowhere, **options)
        assert (said.finding, said.strict) == (UNKNOWN, blamed)


def test_the_trips_come_after_the_place_in_the_order_of_the_user(towns):
    trips = (WORK, Trip("Parents", CENTRE, minutes=60, level=WISHED))
    said = verdict(towns, trips=trips, public=there(*trips))
    assert keys(said) == ["kind", "cities", trip_key("Travail"), trip_key("Parents"), "price"]


def test_bedrooms_that_answer_for_the_rooms_are_the_proof(towns):
    said = judgment(towns, "rooms", Between(5), read("bedrooms", 4, "quatre chambres"))
    assert (said.finding, said.origin, said.quote) == (MET, Origin.TEXT, "quatre chambres")


@pytest.mark.parametrize(
    ("rooms", "outcome"),
    [(5, Outcome.KEPT), (None, Outcome.TO_CHECK), (4, Outcome.DISCARDED)],
)
def test_the_outcome_follows_the_judgments(towns, rooms, outcome):
    said = verdict(towns, Criterion("rooms", REQUIRED, Between(5)), price=340_000, rooms=rooms)
    assert said.outcome is outcome
    assert said.score is None
    assert said.summary is None


def test_a_rental_is_discarded_though_nobody_asked(towns):
    said = verdict(towns, price=900, transaction="rent")
    assert said.judgments[0].reason == "Location, achat demandé"
    assert said.outcome is Outcome.DISCARDED
    assert "transaction" not in keys(verdict(towns, transaction="sale"))


def test_a_wish_never_discards(towns):
    excluded = Criterion("excluded_cities", WISHED, Communes((NANTES,)))
    said = verdict(towns, excluded, price=340_000)
    assert [one.finding for one in said.judgments] == [MET, MET, NOT_MET, MET]
    assert said.outcome is Outcome.KEPT


@pytest.mark.parametrize(
    ("options", "rooms", "price"),
    [
        ({"read_at": NOW}, True, True),
        # The description may still say how many rooms, never a price that the page hides.
        ({}, False, True),
        # Without any, Scout may have failed to find it: it is not a silent one.
        ({"description": " \n"}, False, True),
        ({"opened_at": None, "description": ""}, False, False),
        ({"opened_at": None, "read_at": NOW}, False, False),
        (UNREADABLE["options"] | {"facts": ()}, False, False),
    ],
)
def test_silence_proves_nothing_until_scout_has_looked_everywhere(towns, options, rooms, price):
    for criterion, strict in (
        (Criterion("rooms", REQUIRED, Between(5), strict=True), rooms),
        (Criterion("price", REQUIRED, Between(5), strict=True), price),
    ):
        said = judge(replace(SILENT, criteria=(criterion,)), a_listing(options=options), towns, NOW)
        assert [one.strict for one in said.judgments] == [strict]
        assert said.outcome is (Outcome.DISCARDED if strict else Outcome.TO_CHECK)


def test_only_a_strict_criterion_is_strict(towns):
    said = verdict(towns, Criterion("rooms", REQUIRED, Between(5)), options={"read_at": NOW})
    assert not any(one.strict for one in said.judgments)


# --- Where a fact comes from ----------------------------------------------------------


def read(name: str, value: Any, quote: str) -> Fact:
    return Fact(name, value, Origin.TEXT, quote)


def test_the_most_trusted_fact_speaks_with_its_origin_and_its_quote(towns):
    stated = judgment(towns, "rooms", Between(5), read("rooms", 6, "6 pièces"), rooms=5)
    assert (stated.finding, stated.origin, stated.quote) == (MET, Origin.FIELD, None)
    assert stated.reason == "5 pièces pour 5 demandées"
    told = judgment(towns, "rooms", Between(5), read("rooms", 6, "6 pièces"))
    assert (told.origin, told.quote) == (Origin.TEXT, "6 pièces")


def test_the_last_of_two_equal_facts_speaks(towns):
    texts = read("rooms", 6, "6 pièces"), read("rooms", 4, "4 pièces")
    said = judgment(towns, "rooms", Between(5), *texts)
    assert (said.reason, said.quote) == ("4 pièces, 5 demandées au minimum", "4 pièces")


@pytest.mark.parametrize(
    ("key", "setting", "text", "facts"),
    [
        (
            "price_per_m2",
            Between(maximum=4_000),
            read("living_area", 100, "100 m² environ"),
            {"price": 340_000},
        ),
        (
            "price_per_m2",
            Between(maximum=200),
            read("land_area", 500, "500 m²"),
            PLOT | {"price": 1},
        ),
        ("radius", Within(CENTRE, 20), read("longitude", -1.55, "à Nantes"), {"latitude": 47.23}),
        ("garden", Present(), read("land_area", 500, "terrain de 500 m²"), {}),
        ("lift", FromFloor(3), read("lift", False, "sans ascenseur"), FLAT | {"floor": 4}),
        (
            "floor",
            FloorRange(top_floor=True),
            read("top_floor", False, "un voisin au-dessus"),
            FLAT | {"floor": 4},
        ),
        ("cities", Communes((NANTES,)), read("city", "Nantes", "à Nantes"), NOWHERE),
    ],
)
def test_a_judgment_is_worth_its_least_trusted_fact(towns, key, setting, text, facts):
    said = judgment(towns, key, setting, text, **facts)
    assert (said.origin, said.quote) == (Origin.TEXT, text.quote)


def test_a_fact_that_was_not_used_is_not_quoted(towns):
    """The town has a code: how its name was found doesn't matter."""
    listing = {"insee": "44109", "city": None}
    named = read("city", "Nantes", "à Nantes")
    assert judgment(towns, "cities", Communes((NANTES,)), named, **listing).origin is Origin.FIELD
    top = read("top_floor", False, "un voisin au-dessus")
    said = judgment(towns, "floor", FloorRange(2), top, **FLAT, floor=3)
    assert said.origin is Origin.FIELD


GARAGE = "Au calme. Ni garage ni parking, mais une rue tranquille. Écoles à deux pas."


def test_the_sentence_that_speaks_of_it_is_quoted_and_never_believed(towns):
    """« garage » may be there to say that there is none: Claude reads it, or the user."""
    said = judgment(towns, "parking", Present(), **online(description=GARAGE))
    assert (said.finding, said.origin) == (UNKNOWN, None)
    assert said.reason == "Stationnement à vérifier, le texte dit :"
    assert said.quote == "Ni garage ni parking, mais une rue tranquille."


def test_the_title_of_a_listing_speaks_too(towns):
    title = online(title="Maison avec garage", description="Au calme.")
    assert judgment(towns, "parking", Present(), **title).quote == "Maison avec garage"


def test_nothing_is_quoted_once_the_question_is_settled(towns):
    stated = judgment(towns, "parking", Present(), **online(description=GARAGE), parking_spaces=1)
    assert (stated.finding, stated.quote) == (MET, None)
    read = judgment(towns, "parking", Present(), **online(description=GARAGE, read_at=NOW))
    assert (read.reason, read.quote) == ("Stationnement non précisé", None)


def test_only_the_sales_that_are_excluded_are_looked_for(towns):
    text = online(description="Vendu loué. Mise à prix aux enchères le 12 janvier.")
    said = judgment(towns, "sale_forms", none_of("auction"), **text)
    assert said.quote == "Mise à prix aux enchères le 12 janvier."
    assert judgment(towns, "sale_forms", none_of("life_annuity"), **text).finding is MET


@pytest.mark.parametrize("read_at", [None, NOW])
def test_a_sale_that_is_excluded_and_found_discards(towns, read_at):
    found = read("sale_forms", frozenset({"life_annuity"}), "Viager occupé")
    text = online(description="Viager occupé. Bouquet à débattre.", read_at=read_at)
    said = judgment(towns, "sale_forms", none_of("life_annuity", "auction"), found, **text)
    assert (said.finding, said.reason) == (NOT_MET, "Viager, que vous excluez")
    assert (said.origin, said.quote) == (Origin.TEXT, "Viager occupé")


TENANT = "Le locataire est parti, plus aucun loyer. Libre à la vente."


def test_once_read_a_vague_word_no_longer_asks_for_a_check(towns):
    excluded = none_of("tenanted", "life_annuity")
    before = judgment(towns, "sale_forms", excluded, **online(description=TENANT))
    assert (before.finding, before.quote) == (UNKNOWN, "Le locataire est parti, plus aucun loyer.")
    after = judgment(towns, "sale_forms", excluded, **online(description=TENANT, read_at=NOW))
    assert (after.finding, after.reason, after.quote) == (MET, NOT_A_WORD, None)


@pytest.mark.parametrize("found", [(), ("tenanted",)])
def test_a_sale_that_claude_missed_but_is_named_outright_stays_to_check(towns, found):
    """Its quote may have been refused: better a check for nothing than a life annuity kept."""
    facts = [read("sale_forms", frozenset(found), "Vendu loué")] if found else []
    text = online(description="Vendu loué. Vente en viager.", read_at=NOW)
    said = judgment(towns, "sale_forms", none_of("life_annuity"), *facts, **text)
    assert (said.finding, said.quote) == (UNKNOWN, "Vente en viager.")
    assert said.reason == "Type de vente à vérifier, le texte dit :"
    assert judgment(towns, "sale_forms", none_of("auction"), *facts, **text).finding is MET


def test_a_sale_that_claude_is_not_sure_of_stays_to_check(towns):
    """It may be let, or have been: discarded, a good home is lost, and nobody knows."""
    doubt = read("sale_unsure", frozenset({"tenanted"}), "un T2 en location")
    text = online(description="Un T2 en location. Vente aux enchères.", read_at=NOW)
    said = judgment(towns, "sale_forms", none_of("tenanted"), doubt, **text)
    assert (said.finding, said.origin, said.quote) == (UNKNOWN, Origin.TEXT, "un T2 en location")
    assert said.reason == "Type de vente à vérifier, le texte dit :"
    assert judgment(towns, "sale_forms", none_of("life_annuity"), doubt, **text).finding is MET
    # What is sure comes first, for good and for bad.
    auction = read("sale_forms", frozenset({"auction"}), "Vente aux enchères")
    said = judgment(towns, "sale_forms", none_of("tenanted", "auction"), doubt, auction, **text)
    assert (said.finding, said.quote) == (NOT_MET, "Vente aux enchères")


def test_silence_has_no_origin(towns):
    said = judgment(towns, "rooms", Between(5))
    assert (said.origin, said.quote) == (None, None)


# --- What the kind makes meaningless --------------------------------------------------


@pytest.mark.parametrize(("kind", "name"), [("house", "maisons"), ("building", "immeubles")])
@pytest.mark.parametrize("stated", [{}, {"floor": 0, "lift": False}])
@pytest.mark.parametrize(
    ("key", "setting"), [("floor", FloorRange(not_ground_floor=True)), ("lift", FromFloor(0))]
)
def test_a_whole_building_has_no_floor_and_needs_no_lift(towns, kind, name, stated, key, setting):
    said = judgment(towns, key, setting, kind=kind, **stated)
    assert (said.finding, said.reason) == (MET, f"Ne concerne pas les {name}")
    assert said.origin is Origin.FIELD


def test_a_plot_has_nothing_that_is_built(towns):
    """Even when its site fills every field with zeros."""
    wished = [Criterion(key, WISHED, setting) for key, setting in SETTINGS.items()]
    zeros = {"rooms": 0, "bedrooms": 0, "living_area": 0, "parking_spaces": 0, "floor": 0}
    said = verdict(towns, *wished, kind="land", **zeros)
    meaningless = {
        one.key for one in said.judgments if one.reason == "Ne concerne pas les terrains"
    }
    assert meaningless == {
        *(
            "detached",
            "newness",
            "condition",
            "living_area",
            "rooms",
            "bedrooms",
            "bathrooms",
            "single_level",
        ),
        *("garden", "outdoor_spaces", "pool", "parking", "storage_rooms", "floor", "lift"),
        *("energy_class", "ghg_class", "heating", "year_built"),
    }
    assert {one.finding for one in said.judgments if one.key in meaningless} == {MET}


def test_the_kind_must_be_stated_to_make_a_question_meaningless(towns):
    said = judgment(towns, "floor", FloorRange(2), kind=None)
    assert (said.finding, said.reason) == (UNKNOWN, "Étage non précisé")


# --- Towns and circle together --------------------------------------------------------


@pytest.mark.parametrize(
    ("facts", "key", "finding", "reason"),
    [
        ({}, "cities", MET, "Nantes"),
        (
            {"insee": "44162"},
            "radius",
            MET,
            "Environ 6 km depuis Nantes pour 20 km au maximum",
        ),
        (
            {"insee": "44184"},
            "radius",
            NOT_MET,
            "Environ 52 km depuis Nantes, 20 km au maximum",
        ),
        (NOWHERE, "radius", UNKNOWN, "Commune non précisée"),
        # Maybe in one of the towns, and in the circle anyway.
        (
            {"insee": None, "postcode": "44800"},
            "radius",
            MET,
            "Environ 6 km depuis Nantes pour 20 km au maximum",
        ),
        # Out of the circle, but maybe in one of the towns.
        ({"insee": "75056"}, "radius", UNKNOWN, "Paris, sans plus de précision"),
        ({"insee": "75120"}, "cities", MET, "Paris 20e Arrondissement"),
    ],
)
def test_a_town_or_the_circle_is_enough(towns, facts, key, finding, reason):
    cities = Criterion("cities", REQUIRED, Communes((NANTES, PARIS_20)), strict=True)
    radius = Criterion("radius", REQUIRED, Within(CENTRE, 20), strict=True)
    said = verdict(towns, cities, radius, **facts, options={"read_at": NOW}).judgments
    assert [one.key for one in said] == ["kind", key, "price"]
    assert (said[1].finding, plain(said[1].reason)) == (finding, reason)
    assert said[1].strict


@pytest.mark.parametrize(("cities", "radius"), [(REQUIRED, WISHED), (WISHED, REQUIRED)])
def test_they_are_judged_apart_unless_both_are_required(towns, cities, radius):
    said = verdict(
        towns,
        Criterion("cities", cities, Communes((NANTES,))),
        Criterion("radius", radius, Within(CENTRE, 20)),
    )
    assert keys(said) == ["kind", "cities", "radius", "price"]


# --- Price and margin -----------------------------------------------------------------


@pytest.mark.parametrize("level", [REQUIRED, WISHED])
@pytest.mark.parametrize(
    ("price", "margin", "finding", "reason"),
    [
        (350_000, 5, MET, "350 000 € pour 350 000 € au maximum"),
        (361_000, 5, MET, "361 000 €, dans la marge de 5 %"),
        (367_500, 5, MET, "367 500 €, dans la marge de 5 %"),
        (367_501, 5, NOT_MET, "367 501 €, au-dessus de 350 000 € et de la marge de 5 %"),
        (353_500, 1.5, MET, "353 500 €, dans la marge de 1,5 %"),
        (351_000, 0, NOT_MET, "351 000 €, au-dessus de 350 000 €"),
    ],
)
def test_the_margin_raises_the_maximum(towns, level, price, margin, finding, reason):
    allowed = Criterion("price_margin", level, Between(maximum=margin))
    said = verdict(towns, allowed, price=price)
    assert keys(said) == ["kind", "cities", "price"]
    assert (said.judgments[-1].finding, plain(said.judgments[-1].reason)) == (finding, reason)


@pytest.mark.parametrize(
    ("asked", "price", "finding"),
    [
        (Between(200_000, 350_000), 199_000, NOT_MET),
        (Between(200_000), 199_000, NOT_MET),
        (Between(200_000), 900_000, MET),
        # 330 000 € and 0,1 % give 330 329,99999999994 to a computer.
        (Between(maximum=330_000), 330_330, MET),
        (Between(maximum=330_000), 330_331, NOT_MET),
    ],
)
def test_the_margin_changes_nothing_else(towns, asked, price, finding):
    margin = Criterion("price_margin", WISHED, Between(maximum=0.1))
    said = verdict(towns, Criterion("price", REQUIRED, asked), margin, price=price)
    assert said.judgments[-1].finding is finding


def test_an_ignored_margin_adds_nothing(towns):
    ignored = Criterion("price_margin", IGNORED, Between(maximum=5))
    said = verdict(towns, ignored, price=361_000)
    assert plain(said.judgments[-1].reason) == "361 000 €, au-dessus de 350 000 €"


# --- Words ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("word", "title", "description", "found"),
    [
        ("VERANDA", "Maison", "Belle véranda.", True),
        ("rez de chaussée", "Maison", "Chambre au rez-de-chaussée", True),
        ("jardin", "Maison", "Grand jardinet", False),
        ("jardin", "Jardin", "", True),
        ("jardin", "Maison", "l'arrière-jardin, clos", True),
        ("ville calme", "Maison de ville", "Calme et lumineuse", False),
        ("cœur de ville", "Maison en coeur de ville", "", True),
    ],
)
def test_words_are_whole_and_forgive_case_and_accents(towns, word, title, description, found):
    options = {"title": title, "description": description}
    required = judgment(towns, "words", Words(required=(word,)), options=options)
    assert required.finding is (MET if found else NOT_MET)
    forbidden = judgment(towns, "words", Words(forbidden=(word,)), options=options)
    assert forbidden.finding is (NOT_MET if found else MET)


@pytest.mark.parametrize(
    ("word", "description", "required", "forbidden"),
    [
        ("garage", "Maison, deux garages.", True, False),
        ("garages", "Maison avec garage.", True, False),
        ("gros travaux", "Gros travaux à prévoir.", True, True),
        ("suite parentale", "Deux suites parentales.", True, False),
        ("lieu de vie", "Lieux de vie lumineux.", True, False),
        ("lieux de vie", "Lieu de vie lumineux.", True, False),
        # These two are no plurals.
        ("prix", "Bien pris en charge.", False, False),
        ("bus", "Au bu de la rue.", False, False),
    ],
)
def test_a_plural_is_enough_for_a_required_word_not_to_refuse_a_home(
    towns, word, description, required, forbidden
):
    """What the user wants is looked for generously, and what they refuse to the letter."""
    options = {"title": "À vendre", "description": description}
    wanted = judgment(towns, "words", Words(required=(word,)), options=options)
    assert wanted.finding is (MET if required else NOT_MET)
    refused = judgment(towns, "words", Words(forbidden=(word,)), options=options)
    assert refused.finding is (NOT_MET if forbidden else MET)


@pytest.mark.parametrize(
    ("words", "finding", "reason"),
    [
        (Words(required=("maison",)), MET, "Contient « maison »"),
        (Words(required=("maison", "jardin")), UNKNOWN, "Texte de l'annonce non lu"),
        (Words(forbidden=("viager",)), UNKNOWN, "Texte de l'annonce non lu"),
        (Words(forbidden=("maison",)), NOT_MET, "Contient « maison », mot interdit"),
    ],
)
def test_a_page_without_description_proves_nothing(towns, words, finding, reason):
    """Its site changed, and Scout only finds the title: homes must not vanish for that."""
    options = {"title": "Maison inventée", "description": " ", "read_at": NOW}
    said = verdict(
        towns, Criterion("words", REQUIRED, words, strict=True), price=1, options=options
    )
    one = said.judgments[-1]
    assert (one.key, one.finding, plain(one.reason)) == ("words", finding, reason)


@pytest.mark.parametrize("options", [UNOPENED["options"], UNREADABLE["options"]])
def test_before_the_page_is_read_only_a_forbidden_word_settles_the_question(towns, options):
    options = options | {"title": "Maison en viager"}
    refused = judgment(towns, "words", Words(forbidden=("viager",)), options=options)
    assert plain(refused.reason) == "Contient « viager », mot interdit"
    for words in (Words(required=("jardin",)), Words(required=("maison",))):
        said = judgment(towns, "words", words, options=options)
        assert (said.finding, said.reason) == (UNKNOWN, "Texte de l'annonce non lu")


@pytest.mark.parametrize("title", ["", "Maison"])
def test_a_blank_word_asks_nothing(towns, title):
    blank = Words(required=("jardin", " "), forbidden=("", "!"))
    assert judgment(towns, "words", blank, options={"title": title}).finding is MET
