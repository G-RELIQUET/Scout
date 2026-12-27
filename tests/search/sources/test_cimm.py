"""Cimm, on invented pages that have the bones of the real ones."""

import asyncio
from pathlib import Path

import pytest

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.geo import distance, load_towns
from scout.core.listing import (
    Channel,
    EnergyClass,
    Facts,
    Kind,
    ListingDraft,
    Origin,
    SaleForm,
    Seller,
    Transaction,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Target
from scout.search.sources.cimm import Cimm
from scout.search.sources.city_page import Results, TownPage, TownSource

PAGES = Path(__file__).parents[2] / "fixtures" / "cimm"
HOME = "https://cimm.com"
SEARCH = f"{HOME}/search/achat"
RESULTS = f"{SEARCH}/bien/nantes-44000"
FLAT = f"{HOME}/bien/deux-pieces-invente-avec-une-cave-p90011"
HOUSE = f"{HOME}/bien/maison-mitoyenne-1-cote-5-pieces-les-ponts-de-ce-49130-p90021"
PLOT = f"{HOME}/bien/terrain-constructible-905-m2-beaufort-en-anjou-49250-p90031"
FIRST_CARD = "maison-inventee-avec-un-jardin-p90001"


def page(url: str, name: str, *changes: tuple[str, str]) -> Page:
    """The invented page, once changed the way a site could."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return Page(url, text)


def read(url: str, name: str, *changes: tuple[str, str]) -> ListingDraft:
    return Cimm().read_page(page(url, name, *changes))


def results(*changes: tuple[str, str], name: str = "results.html") -> Results:
    return Cimm().read_results(page(RESULTS, name, *changes), load_towns())


def first_card(operation: str = "Vente", sort: str = "Maison") -> tuple[str, str]:
    """What it says of itself, in other words than « Vente » and « Maison »."""
    said = '<p class="detail">{}</p><p class="detail">{}</p><p class="detail">6 pièces'
    return said.format("Vente", "Maison"), said.format(operation, sort)


def searches(*zones: tuple[set[Kind], set[str]]) -> list[TownPage]:
    """What is asked of the site when each of these kinds is looked for in each of these towns."""
    scope = Scope(tuple(Zone(frozenset(kinds), frozenset(codes)) for kinds, codes in zones))
    return list(Cimm().town_pages(Target(scope, load_towns())))


class Door:
    def __init__(self, listed: bytes) -> None:
        self.listed = listed

    async def file(self, url: str) -> bytes:
        assert url == f"{HOME}/sitemap.xml"
        return self.listed


# --- The list -------------------------------------------------------------------


def test_the_list_says_all_that_is_online():
    """Its other addresses are those of the site itself."""
    listed = (PAGES / "sitemap.xml").read_bytes()
    assert asyncio.run(Cimm().online(Door(listed))) == {"90001", "90002", "90003", "90004"}


def test_a_list_that_holds_no_listing_is_a_change_of_the_site():
    listed = (PAGES / "sitemap.xml").read_bytes().replace(b"/bien/", b"/annonce/")
    with pytest.raises(SiteChangedError):
        asyncio.run(Cimm().online(Door(listed)))


# --- The searches ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "word"),
    [
        (Kind.HOUSE, "maison"),
        (Kind.APARTMENT, "appartement"),
        (Kind.LAND, "terrain"),
        (Kind.BUILDING, "immeuble"),
    ],
)
def test_a_single_kind_has_its_own_search(kind, word):
    assert kind in Cimm.info.kinds
    assert searches(({kind}, {"44109"})) == [
        TownPage(f"{word} 44109", (f"{SEARCH}/{word}/nantes-44000",))
    ]


def test_several_kinds_are_asked_for_together():
    """Whatever the searches of the user that want them: one page shows them all."""
    both = searches(({Kind.HOUSE, Kind.APARTMENT}, {"44109"}))
    assert both == [TownPage("bien 44109", (RESULTS,))]
    apart = searches(({Kind.HOUSE}, {"44109", "49007"}), ({Kind.LAND}, {"44109"}))
    assert [search.name for search in apart] == ["bien 44109", "bien 49007"]


def test_nothing_is_asked_when_nothing_is_looked_for():
    assert searches() == []
    assert searches((set(), {"44109"})) == []


def test_every_town_is_near_one_that_is_asked():
    """The results stop at 15 km, and a home may be 7 km away from the centre of its town."""
    towns = load_towns()
    nantes = towns.get("44109")
    wanted = towns.within(nantes.latitude, nantes.longitude, 30)
    asked = [
        towns.get(search.name.removeprefix("maison "))
        for search in searches(({Kind.HOUSE}, {town.insee for town in wanted}))
    ]
    for town in wanted:
        assert any(
            distance(town.latitude, town.longitude, one.latitude, one.longitude) <= 15 - 7
            for one in asked
        ), town.name
    assert len(asked) < len(wanted) / 3
    assert asked[0] is nantes
    assert asked == sorted(asked, key=lambda town: -town.population)


@pytest.mark.parametrize(
    ("insee", "whole", "address"),
    [
        ("69383", "69123", "lyon-69001"),  # a district
        ("44004", "44163", "vair-sur-loire-44150"),  # a former town
    ],
)
def test_a_part_of_a_town_is_asked_as_the_whole(insee, whole, address):
    found = searches(({Kind.HOUSE}, {insee, whole}))
    assert found == [TownPage(f"maison {whole}", (f"{SEARCH}/maison/{address}",))]
    assert searches(({Kind.HOUSE}, {insee})) == found


@pytest.mark.parametrize(
    ("insee", "address"),
    [("49246", "les-ponts-de-ce-49130"), ("49138", "les-bois-d-anjou-49250")],
)
def test_a_town_is_written_without_accents_nor_apostrophes(insee, address):
    assert searches(({Kind.HOUSE}, {insee}))[0].addresses == (f"{SEARCH}/maison/{address}",)


def test_a_place_without_a_postcode_can_not_be_asked():
    assert searches(({Kind.HOUSE}, {"98411"})) == []


def test_the_landmark_is_a_search_like_the_others():
    assert isinstance(Cimm(), TownSource)
    assert searches(({Kind.HOUSE}, {"38185"}))[0].addresses == (Cimm.landmark,)


# --- The results ----------------------------------------------------------------


def test_each_card_of_the_results_is_read():
    found = results()
    assert [lead.known for lead in found.leads] == [
        Facts(
            transaction=Transaction.SALE,
            kind=Kind.HOUSE,
            city="Rezé",
            postcode="44400",
            price=312_700,
            living_area=131.5,
            rooms=6,
            bedrooms=4,
        ),
        Facts(  # its price is on request
            transaction=Transaction.SALE,
            kind=Kind.APARTMENT,
            city="Nantes",
            postcode="44000",
            living_area=43.5,
            rooms=2,
            bedrooms=1,
        ),
        Facts(  # « 1 pièce », « surface habitable »: of a plot, nonsense
            transaction=Transaction.SALE,
            kind=Kind.LAND,
            city="Saint-Géréon",
            postcode="44150",
            price=64_300,
            land_area=840,
        ),
        Facts(
            transaction=Transaction.SALE,
            kind=Kind.OTHER,
            city="Saint-Herblain",
            postcode="44800",
            price=149_200,
        ),
        Facts(  # its « surface totale » may hold a cellar, a garage, or the land
            transaction=Transaction.SALE, kind=Kind.HOUSE, city="Vertou", postcode="44120"
        ),
    ]
    assert [lead.external_id for lead in found.leads] == [f"9000{n}" for n in range(1, 6)]
    assert found.leads[0].url == f"{HOME}/bien/{FIRST_CARD}"
    assert {fact.origin for lead in found.leads for fact in lead.facts} == {Origin.ADDRESS}
    assert (found.total, found.following) == (17, f"{RESULTS}?page=2")


def test_each_card_leads_to_a_single_town():
    """Two towns have the postcode of « 44150, Saint-Géréon », which has joined one of them."""
    towns = load_towns()
    found = [
        [town.part_of or town.insee for town in towns.of(lead.known)] for lead in results().leads
    ]
    assert found == [["44143"], ["44109"], ["44003"], ["44162"], ["44215"]]


def test_a_name_that_no_town_holds_is_left_to_its_postcode():
    lead = results(("44150, Saint-Géréon", "44150, Lieu Inventé")).leads[2]
    assert (lead.known.city, lead.known.insee) == ("Lieu Inventé", None)
    assert {town.insee for town in load_towns().of(lead.known)} == {"44003", "44163"}


def test_a_shop_is_shown_and_nobody_wants_it():
    """The total of the site counts it: without it, the page would seem to be cut."""
    everything = Zone(Cimm.info.kinds, frozenset({"44143", "44162"}))
    target = Target(Scope((everything,)), load_towns())
    assert [target.wants(lead) for lead in results().leads] == [True, False, False, False, False]


@pytest.mark.parametrize(
    ("label", "kind"),
    [
        ("Propriété", Kind.HOUSE),
        ("Immeuble", Kind.BUILDING),
        ("Bureau", Kind.OTHER),
        ("Commerce", Kind.OTHER),
        ("Local commercial", Kind.OTHER),
        ("Garage", Kind.OTHER),
        ("Parking", Kind.OTHER),
        ("Cave", Kind.OTHER),
        ("Péniche", None),  # not known: its page will be opened
    ],
)
def test_a_card_says_its_kind(label, kind):
    known = results(first_card(sort=label)).leads[0].known
    assert (known.kind, known.transaction) == (kind, Transaction.SALE)


def test_a_studio_has_one_room():
    known = results(("2 pièces", "1 pièce"), ("43,5 m²", "24,5 m²")).leads[1].known
    assert (known.rooms, known.bedrooms) == (1, None)


def test_a_rental_is_not_for_sale():
    kept = results(first_card("Location")).leads
    assert [lead.external_id for lead in kept] == ["90002", "90003", "90004", "90005"]


def test_a_life_annuity_has_its_own_word():
    known = results(first_card("Viager")).leads[0].known
    assert (known.transaction, known.sale_forms) == (Transaction.SALE, {SaleForm.LIFE_ANNUITY})


def test_the_title_in_the_address_of_a_card_is_read_too():
    lead = results((FIRST_CARD, "maison-inventee-vendue-louee-p90001")).leads[0]
    assert lead.known.sale_forms == {SaleForm.TENANTED}
    assert lead.known.price == 312_700


def test_a_card_that_leads_to_no_listing_is_left_out():
    kept = results((f"/bien/{FIRST_CARD}", "/page/vendre-un-bien-avec-cimm")).leads
    assert [lead.external_id for lead in kept] == ["90002", "90003", "90004", "90005"]


def test_a_home_shown_beside_the_results_is_not_one_of_them():
    beside = f'<div class="similar-realties"><a class="realty-card" href="{FLAT}"></a></div>'
    assert len(results(("<template id", f"{beside}<template id")).leads) == 5


def test_a_town_without_its_postcode_is_still_a_town():
    known = results(("44400, Rezé", "Rezé")).leads[0].known
    assert (known.city, known.postcode) == ("Rezé", None)


def test_the_last_page_has_no_next_one():
    assert results(('<li class="next">', '<li class="previous">')).following is None


def test_the_address_of_the_next_page_is_whole():
    assert results((f'{RESULTS}?page=2">&gt;', '?page=2">&gt;')).following == f"{RESULTS}?page=2"


def test_a_search_may_find_nothing():
    assert results(name="nothing.html") == Results(leads=(), following=None, total=0)


def test_a_town_that_the_site_does_not_know_has_no_page():
    """The site then shows what it sells in the whole country."""
    with pytest.raises(PageGoneError):
        results(('name="citycode" value="44109"', 'name="citycode" value=""'))


@pytest.mark.parametrize(
    "change",
    [
        ('name="citycode"', 'name="insee"'),
        ('class="header-results', 'class="results-header'),
        ("17 résultats", "Résultats"),
    ],
)
def test_results_of_another_shape_are_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        results(change)


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    ["maison-inventee", "-terrain-invente-de-840m-", "local-invente-210.50-m.", "bien"],
)
def test_an_address_holds_a_number(title):
    draft = Cimm().read_address(f"{HOME}/bien/{title}-p99")
    assert (draft.source, draft.external_id, draft.facts) == ("cimm", "99", ())
    assert (draft.channel, draft.url) == (Channel.SITE, f"{HOME}/bien/{title}-p99")


def test_what_a_person_wrote_in_an_address_is_not_a_fact():
    """Its town may be the nearest large one, and « vendu » is said of homes still for sale."""
    title = "vendu-appartement-3-pieces-60-m2-nantes-44000"
    assert Cimm().read_address(f"{HOME}/bien/{title}-p99").facts == ()


@pytest.mark.parametrize(
    ("title", "form"),
    [
        ("maison-inventee-en-viager-occupe", SaleForm.LIFE_ANNUITY),
        ("studio-invente-vendu-loue", SaleForm.TENANTED),
        ("t1-invente-en-residence-services", SaleForm.MANAGED_RESIDENCE),
    ],
)
def test_an_address_may_tell_a_sale_that_is_not_ordinary(title, form):
    assert Cimm().read_address(f"{HOME}/bien/{title}-p99").known.sale_forms == {form}


@pytest.mark.parametrize(
    "url",
    [
        HOME,
        f"{HOME}/agences",
        RESULTS,
        f"{HOME}/bien/maison-inventee",
        f"{HOME}/bien/maison-inventee-p99/contact",
        f"{HOME}/bien/maison-inventee-p99?partage=1",
        "https://agence.example/bien/maison-inventee-p99",
        "https://cimm-com/bien/maison-inventee-p99",
    ],
)
def test_any_other_address_is_not_a_listing(url):
    assert Cimm().read_address(url) is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="Nantes",
        latitude=47.21,
        longitude=-1.55,
        price=158_400,  # with the fees, that the buyer pays here
        condo_fees=743,
        living_area=43.5,
        rooms=2,
        bedrooms=1,
        lift=True,
        energy_class=EnergyClass.D,
        ghg_class=EnergyClass.B,
        seller=Seller.PROFESSIONAL,
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert (draft.source, draft.external_id, draft.url) == ("cimm", "90011", FLAT)
    assert draft.title == "Deux pièces inventé avec une cave"
    assert draft.description.splitlines() == [
        "Un appartement inventé, avec sa cave.",
        "",
        "Il n'existe pas. Prix hors honoraires : 149 500 €.",
    ]
    assert draft.photos == tuple(f"https://photos.example/90011{one}?width=1200" for one in "ab")


def test_a_house_is_read_whole():
    """From the other program of the agencies: its title is made up, its energy class a picture."""
    draft = read(HOUSE, "house.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        detached=False,
        city="Les Ponts-de-Cé",
        postcode="49130",
        latitude=47.42,
        longitude=-0.52,
        price=243_800,
        living_area=118.4,
        rooms=5,
        bedrooms=3,
        pool=True,
        energy_class=EnergyClass.E,
        ghg_class=EnergyClass.C,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.title == ""
    assert draft.description == "Une maison inventée, avec trois chambres."
    assert len(draft.photos) == 1


def test_a_plot_has_its_area_in_its_title():
    """And the bedrooms of the house that is shown below are not its own."""
    draft = read(PLOT, "plot.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="Beaufort-en-Anjou",
        postcode="49250",
        price=58_700,
        land_area=905,
        seller=Seller.PROFESSIONAL,
    )
    assert (draft.title, draft.description, draft.photos) == ("", "", ())


@pytest.mark.parametrize(
    ("sort", "detached", "single_level"),
    [
        ("Maison individuelle, 5 pièces", True, None),
        ("Maison Plain-pied, 5 pièces", None, True),
        ("Maison ancienne, 5 pièces", None, None),
    ],
)
def test_the_title_that_the_site_makes_up_says_what_sort_of_house_it_is(
    sort, detached, single_level
):
    known = read(HOUSE, "house.html", ("Maison mitoyenne 1 côté, 5 pièces", sort)).known
    assert (known.detached, known.single_level) == (detached, single_level)


def test_a_listing_that_nobody_titled_has_no_title():
    """« bien-p90002 »: its address says so."""
    assert read(FLAT, "flat.html", ("Deux pièces inventé avec une cave", "Bien")).title == ""


def test_a_home_to_let_has_no_price_of_sale():
    """Nobody is led to one, unless its agency changes its mind."""
    rented = ("<span>Vente</span>", "<span>Location</span>"), ("243 800€", "1 100€ /mois")
    title = ("À vendre - ", "À louer - ")
    draft = read(HOUSE, "house.html", *rented, title)
    assert (draft.known.transaction, draft.known.price) == (Transaction.RENT, None)
    assert (draft.title, draft.known.postcode) == ("", "49130")


def test_offices_say_what_they_are():
    known = read(FLAT, "flat.html", ("<span>Appartement</span>", "<span>Bureau</span>")).known
    assert known.kind is Kind.OTHER


def test_a_price_on_request_is_no_price():
    assert read(FLAT, "flat.html", ("158 400€", "Prix sur demande")).known.price is None


@pytest.mark.parametrize(
    "change",
    [
        ('data-lat="47.21"', 'data-lat="?"'),
        ('id="property-map-container"', 'id="map"'),
    ],
)
def test_a_page_may_come_without_a_position(change):
    known = read(FLAT, "flat.html", change).known
    assert (known.latitude, known.longitude) == (None, None)
    assert known.price == 158_400


def test_the_postcode_tells_where_a_former_town_is():
    known = read(
        HOUSE,
        "house.html",
        ("Les Ponts-de-Cé (49130)", "Saint-Géréon (44150)"),
        ('data-lat="47.42" data-lng="-0.52"', 'data-lat="47.37" data-lng="-1.20"'),
    ).known
    assert (known.city, known.latitude, known.longitude) == ("Saint-Géréon", 47.37, -1.2)


@pytest.mark.parametrize(
    ("url", "name", "change"),
    [
        (FLAT, "flat.html", ("diag-row active", "diag-row")),
        (HOUSE, "house.html", ("Classe énergie E, Classe climat C", "Sans DPE.")),
        (HOUSE, "house.html", ("énergie E, Classe climat C", "énergie En cours, Classe climat G2")),
    ],
)
def test_an_energy_class_that_nobody_gave_is_unknown(url, name, change):
    known = read(url, name, change).known
    assert (known.energy_class, known.ghg_class) == (None, None)


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize(
    "word", ["Vendu", "VENDUE", "Sous compromis", "Sous-compromis de vente", "Sous offre"]
)
def test_a_banner_says_that_a_home_can_no_longer_be_bought(word):
    banner = ("Double vitrage", word)
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", banner)
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", ("<span>Vente</span>", f"<span>{word}</span>"))


@pytest.mark.parametrize(
    "change",
    [
        # Another home, at the bottom of the page.
        ('<p class="detail">Vente</p>', '<p class="detail">Sous compromis</p>'),
        ("Un appartement inventé, avec sa cave.", "Vendu avec sa cave."),
        ("<!-- Colonne DPE -->", "<!-- Vendu -->"),
    ],
)
def test_a_home_is_not_sold_because_the_word_is_somewhere(change):
    assert read(FLAT, "flat.html", change).known.price == 158_400


def test_a_listing_that_leads_elsewhere_is_gone():
    with pytest.raises(PageGoneError):
        read(HOME, "flat.html")


@pytest.mark.parametrize("change", [("<h1>", "<h2>"), ("<span>Vente</span>", "<span>Troc</span>")])
def test_a_page_of_another_shape_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(FLAT, "flat.html", change)


def test_what_a_page_no_longer_has_is_only_missing():
    draft = read(
        FLAT,
        "flat.html",
        (" | Cimm Immobilier", ""),
        ('class="description-text"', 'class="text"'),
        ('class="price"', 'class="amount"'),
        ("reponsible_fees", "fees"),
        ('class="equipments flex-start"', 'class="features"'),
        ("diag-bar", "bar"),
        ('class="main-photo"', 'class="photo"'),
        ('id="gallery-track"', 'id="track"'),
        ('id="property-map-container"', 'id="map"'),
    )
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        living_area=43.5,
        rooms=2,
        seller=Seller.PROFESSIONAL,
    )
    assert (draft.title, draft.description, draft.photos) == ("", "", ())


def test_what_makes_no_sense_is_left_out():
    known = read(
        FLAT,
        "flat.html",
        ("2 pièces", "plusieurs pièces"),
        ("43,5 m²", "0 m²"),
        ("742,60€", "à préciser"),
        ("1 chambre", "chambres"),
        ('<div class="diag-bar"> D </div>', '<div class="diag-bar"> Vierge </div>'),
    ).known
    assert (known.rooms, known.living_area, known.condo_fees, known.bedrooms) == (None,) * 4
    assert (known.energy_class, known.ghg_class) == (None, EnergyClass.B)
