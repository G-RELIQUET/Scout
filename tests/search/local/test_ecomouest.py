"""The sites made by E-comouest, on an invented agency."""

import asyncio

import pytest

from scout.core.agency import Clues
from scout.core.errors import PageGoneError, SoldError
from scout.core.geo import load_towns
from scout.core.listing import Facts, Kind, Seller, Transaction
from scout.core.scope import Scope, Zone
from scout.core.state import SourceInfo
from scout.search.local.ecomouest import Ecomouest
from scout.search.sources.base import GONE, Page, Target

SITE = "https://www.agence.example"
INFO = SourceInfo(key="agence.example", label="Agence", home=f"{SITE}/", kinds=frozenset(Kind))
HOUSES, FLATS = "r7-i1-maisons-a-vendre.html", "r8-i1-appartements.html"
LISTS = Clues(lists=(f"{SITE}/{HOUSES}", f"{SITE}/{FLATS}"))
AGENCY = Ecomouest().source(INFO, LISTS)
SIGNATURE = '<a href="#" class="ecom">Création et référencement site immobilier E-comouest</a>'


def html(*links: str) -> str:
    """« r7-i1-maisons.html Maisons » is an address, then the words that lead there."""
    pairs = (link.partition(" ") for link in links)
    return "".join(f'<a href="/{url}">{words}</a>' for url, _, words in pairs)


HOME = Page(
    f"{SITE}/",
    html(
        f"{HOUSES} Maisons",
        f"{FLATS} Appartements",
        "r11-i1-location-a-l-annee.html Location à l'année",
        "r20-i1-locaux-professionnels.html Locaux professionnels",
        "r22-i1-ventes-realisees.html Ventes réalisées",
        "a1-u3-mentions-legales.html Mentions légales",
        "b41-u12-coup-de-coeur.html Maison à vendre",
    )
    + SIGNATURE,
)


def listing(
    *,
    name="Maison du puits",
    town="CLISSON",
    price="Prix FAI : 243 000 €",
    text="Une maison de 112 M².",
):
    return f"""<title>Vente Maison {town} - {name}</title><h1>{name}</h1>
    <div class="ref"><span>Réf.: 1204</span></div><div class="region"><span>{town}</span></div>
    <div class="prix"><span>{price}</span></div><h2>Description</h2>
    <p>{text} Elle est inventée, avec un puits dans la cour et des pommiers au fond du jardin.</p>
    <footer>Agence, 1 rue Inventée - 44190 CLISSON</footer>"""


class Site:
    """Stands for the door: its lists, and the same page for every listing. It has no map."""

    def __init__(self, page: str | None = None) -> None:
        homes = (f"b{number}-u7-maison.html" for number in range(33, 41))
        self.held = {f"{SITE}/{HOUSES}": html(*homes)}
        self.listing = listing() if page is None else page
        self.asked: list[str] = []

    async def results(self, url: str) -> Page:
        self.asked.append(url.removeprefix(f"{SITE}/"))
        return Page(url, self.held.get(url, ""))

    async def page(self, url: str) -> Page:
        self.asked.append(url.removeprefix(f"{SITE}/"))
        return Page(url, self.listing)

    def results_left(self) -> int:
        return 150


def look(site: Site, home: Page = HOME) -> Clues | None:
    return asyncio.run(Ecomouest().look(INFO, home, site))


def test_a_site_is_known_by_its_signature():
    assert Ecomouest().knows(HOME)
    assert not Ecomouest().knows(Page(f"{SITE}/", HOME.text.replace(SIGNATURE, "")))


def test_the_lists_of_homes_for_sale_are_kept_and_two_listings_are_tried():
    site = Site()
    assert look(site) == LISTS
    assert site.asked == [HOUSES, "b40-u7-maison.html", "b39-u7-maison.html"]


def test_a_short_list_is_not_enough_for_a_look():
    """Its only home may be sold, and the next list has others."""
    site = Site()
    site.held = {
        f"{SITE}/{HOUSES}": html("b40-u7-a.html"),
        f"{SITE}/{FLATS}": html("b41-u8-b.html"),
    }
    assert look(site) == LISTS
    assert site.asked == [HOUSES, FLATS, "b41-u8-b.html", "b40-u7-a.html"]


def test_a_district_in_place_of_the_town_is_no_reason_to_leave_the_site():
    assert look(Site(listing(town="CENTRE", name="T3 avec un puits"))) == LISTS
    assert look(Site(listing(text="Une belle maison."))) == LISTS  # a town, and no area


@pytest.mark.parametrize(
    "page", [listing(town="CENTRE", text="Un T3."), listing(price="Nous consulter"), ""]
)
def test_a_site_whose_listings_say_nothing_is_left_to_the_next_reader(page):
    site = Site(page)
    assert look(site) is None
    assert len(site.asked) == 3


def test_a_site_without_a_list_of_homes_for_sale_is_left_to_the_next_reader():
    site = Site()
    assert look(site, Page(HOME.url, html("r11-i1-location.html Location") + SIGNATURE)) is None
    assert site.asked == []


def test_each_list_is_followed_by_its_arrow_and_each_home_is_counted_once():
    following = "r7-i2-maisons-a-vendre.html"
    arrow = f'<a href="/{following}"><img src="/img/suivant.png"/></a>'
    site = Site()
    site.held = {
        f"{SITE}/{HOUSES}": html("b40-u7-a.html", "b39-u7-b.html", FLATS) + arrow,
        f"{SITE}/{following}": html("b9-u7-c.html", HOUSES, "b12-u11-a-l-annee.html"),
        f"{SITE}/{FLATS}": html("b39-u8-b.html", "b35-u8-d.html", "r8-i1-appartements.html 1"),
    }
    target = Target(Scope((Zone(frozenset(Kind), frozenset()),)), load_towns(), local=True)
    found = asyncio.run(AGENCY.discover(target, site))
    assert [lead.external_id for lead in found.leads] == ["9", "35", "39", "40"]  # newest last
    assert site.asked == [HOUSES, following, FLATS]


@pytest.mark.parametrize(
    ("path", "reference"),
    [
        ("b587-u7-maison-clisson.html", "587"),
        ("b587-u8-maison-%C3%A0-vendre.html", "587"),
        ("b587-u11-location-a-l-annee.html", None),  # the section of the rentals
        ("b587-u22-maison-clisson.html", None),  # that of the homes sold
        ("b587-u7-maison/clisson.html", None),
        ("r7-i1-maisons-a-vendre.html", None),
        ("404.asp", None),
    ],
)
def test_only_the_homes_of_the_lists_for_sale_are_listings(path, reference):
    lead = AGENCY.read_address(f"{SITE}/{path}")
    assert (lead and lead.external_id) == reference
    assert AGENCY.read_address(f"https://ailleurs.example/{path}") is None


def test_a_listing_is_read():
    draft = AGENCY.read_page(Page(f"{SITE}/b587-u7-maison-clisson.html", listing()))
    assert (draft.source, draft.external_id) == (INFO.key, "587")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        price=243_000,
        city="Clisson",
        seller=Seller.PROFESSIONAL,
    )


@pytest.mark.parametrize(
    ("town", "city"),
    [("CLISSON", "Clisson"), ("GORGES", None), ("GETIGNÉ", "Gétigné"), ("LE HAMEAU", None)],
)
def test_the_town_is_the_one_that_the_title_begins_with(town, city):
    """And not the next one, that the agency boasts of. Two towns are called Gorges."""
    held = listing(town=town, name="À deux pas de CLISSON")
    draft = AGENCY.read_page(Page(f"{SITE}/b587-u7-a-deux-pas-de-clisson.html", held))
    assert (draft.known.city, draft.known.postcode) == (city, None)


def test_a_home_that_is_sold_or_gone():
    with pytest.raises(SoldError):
        AGENCY.read_page(Page(f"{SITE}/b587-u7-maison-clisson.html", listing(price="VENDU")))
    with pytest.raises(PageGoneError) as gone:
        AGENCY.read_page(Page(f"{SITE}/404.asp", listing()))
    assert str(gone.value) == GONE
