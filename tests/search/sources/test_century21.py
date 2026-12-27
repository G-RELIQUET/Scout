"""Century 21, on invented pages that have the bones of the real ones."""

import asyncio
from pathlib import Path

import pytest

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.geo import load_towns
from scout.core.listing import (
    EnergyClass,
    Facts,
    Heating,
    Kind,
    ListingDraft,
    Origin,
    OutdoorSpace,
    Seller,
    StorageRoom,
    Transaction,
    View,
)
from scout.core.scope import Scope, Zone
from scout.search.robots import Robots
from scout.search.sources.base import Page, Target
from scout.search.sources.century21 import Century21
from scout.search.sources.city_page import Results, TownSource

PAGES = Path(__file__).parents[2] / "fixtures" / "century21"
SITE = "https://www.century21.fr"
SEARCH = f"{SITE}/annonces/achat-maison/v-st+herblain/"
HOUSE = f"{SITE}/trouver_logement/detail/99001001/"
FLAT = f"{SITE}/trouver_logement/detail/9900200311/"
TOWNS = load_towns()
HOUSES = frozenset({Kind.HOUSE})


def changed(name: str, *changes: tuple[str, str]) -> str:
    """The invented page, once changed the way a site could."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return text


def results(*changes: tuple[str, str], name: str = "results.html", url: str = SEARCH) -> Results:
    return Century21().read_results(Page(url, changed(name, *changes)), TOWNS)


def read(url: str, name: str, *changes: tuple[str, str]) -> ListingDraft:
    return Century21().read_page(Page(url, changed(name, *changes)))


def test_it_is_a_site_read_town_by_town():
    assert isinstance(Century21(), TownSource)


# --- The list -------------------------------------------------------------------


def online(file: bytes) -> frozenset[str]:
    class Door:
        async def file(self, url: str) -> bytes:
            assert url == f"{SITE}/sitemap-vente_detail.xml"
            return file

    return asyncio.run(Century21().online(Door()))


def test_the_list_holds_the_number_of_each_home_for_sale():
    assert online((PAGES / "sitemap.xml").read_bytes()) == {"99001001", "99001002", "9900200311"}


@pytest.mark.parametrize(
    "file",
    [
        b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>',
        b"<urlset><url><loc>https://www.century21.fr/bien/99001001/</loc></url></urlset>",
        b"<sitemapindex><sitemap><loc>https://www.century21.fr/1.xml</loc></sitemap></sitemapindex>",
    ],
)
def test_a_list_without_any_home_is_a_change_of_the_site(file):
    with pytest.raises(SiteChangedError):
        online(file)


# --- The searches ---------------------------------------------------------------


def searches(*codes: str, kinds: frozenset[Kind] = HOUSES) -> dict[str, list[str]]:
    """The end of the addresses of each search, by its name."""
    target = Target(Scope((Zone(kinds, TOWNS.reachable(codes)),)), TOWNS)
    pages = Century21().town_pages(target)
    asked = {
        page.name: [one.removeprefix(f"{SITE}/annonces/achat-") for one in page.addresses]
        for page in pages
    }
    assert len(asked) == len(pages)  # no two searches have the same name
    return asked


@pytest.mark.parametrize(
    ("insee", "name", "postcode"),
    [
        ("44162", "st+herblain", "44800"),
        ("44172", "ste+luce+sur+loire", "44980"),
        ("44143", "reze", "44400"),
        ("95313", "l+isle+adam", "95290"),
        ("17415", "saintes", "17100"),  # the only one that keeps its name in full
        ("13096", "stes+maries+de+la+mer", "13460"),
        ("52449", "sts+geosmes", "52200"),
    ],
)
def test_a_town_is_asked_for_as_the_site_writes_it(insee, name, postcode):
    """With its postcode too: the site may know another town of this name."""
    addresses = [f"maison/v-{name}/", f"maison/cpv-{postcode}_{name}/"]
    assert searches(insee)[f"maison v-{name}"] == addresses


def test_two_towns_may_have_a_name_with_the_same_letters():
    """« La Rivière » in Gironde and « Larivière », Angles in Vendée and Anglès in Tarn."""
    assert list(searches("90062")) == ["maison v-lariviere"]
    assert list(searches("85004")) == ["maison cpv-85750_angles"]


def test_a_town_of_several_postcodes_is_a_single_search():
    codes = ("44000", "44100", "44200", "44300")
    by_code = [f"maison/cpv-{code}_nantes/" for code in codes]
    assert searches("44109") == {"maison v-nantes": ["maison/v-nantes/", *by_code]}


def test_a_name_that_several_towns_have_is_asked_for_with_its_postcode():
    """« v-st+nazaire » has no page, or it is that of the largest."""
    loire = ["maison/cpv-44600_st+nazaire/", "maison/v-st+nazaire/"]
    assert searches("44184", "66186") == {
        "maison cpv-44600_st+nazaire": loire,
        "maison cpv-66570_st+nazaire": ["maison/cpv-66570_st+nazaire/"],
    }


def test_each_postcode_only_shows_a_part_of_a_town():
    assert searches("83118") == {
        "maison cpv-83530_st+raphael": ["maison/cpv-83530_st+raphael/", "maison/v-st+raphael/"],
        "maison cpv-83700_st+raphael": ["maison/cpv-83700_st+raphael/"],
    }


def test_a_large_city_is_asked_for_by_district():
    assert searches("75116", "75120", "69383") == {
        "maison cpv-75020_paris": ["maison/cpv-75020_paris/"],
        "maison cpv-75016_paris": ["maison/cpv-75016_paris/"],
        "maison cpv-75116_paris": ["maison/cpv-75116_paris/"],
        "maison cpv-69003_lyon": ["maison/cpv-69003_lyon/"],
    }


@pytest.mark.parametrize(
    ("insee", "names"),
    [
        ("44003", ["v-ancenis", "v-st+gereon", "v-ancenis+st+gereon"]),
        ("49023", ["v-beaupreau", "v-beaupreau+en+mauges"]),  # « communes.csv » has both
        ("93070", ["cpv-93400_st+ouen", "v-st+ouen+sur+seine"]),  # Loir-et-Cher has one too
    ],
)
def test_a_town_keeps_the_results_of_its_former_names(insee, names):
    assert [name.removeprefix("maison ") for name in searches(insee)][: len(names)] == names


def test_a_former_town_has_the_postcode_of_the_one_that_it_joined():
    addresses = ["maison/v-le+vieil+bauge/", "maison/cpv-49150_le+vieil+bauge/"]
    assert searches("49018")["maison v-le+vieil+bauge"] == addresses


def test_a_town_without_any_postcode_is_asked_for_by_its_name():
    assert searches("98412") == {
        "maison v-archipel+des+kerguelen": ["maison/v-archipel+des+kerguelen/"]
    }


def test_only_the_kinds_that_someone_looks_for_are_asked_for():
    kinds = frozenset({Kind.APARTMENT, Kind.LAND, Kind.BUILDING, Kind.OTHER})
    assert {name: found[0] for name, found in searches("44162", kinds=kinds).items()} == {
        "appartement v-st+herblain": "appartement/v-st+herblain/",
        "terrain v-st+herblain": "terrain/v-st+herblain/",
        "immeuble v-st+herblain": "immeuble/v-st+herblain/",
    }


def test_the_largest_towns_come_first_whatever_the_kind():
    both = searches("44143", "44109", "44162", kinds=frozenset({Kind.HOUSE, Kind.APARTMENT}))
    towns = ["v-nantes", "v-st+herblain", "v-reze"]
    assert list(both) == [f"{kind} {town}" for town in towns for kind in ("maison", "appartement")]


def test_no_search_is_one_that_the_site_closes_to_robots():
    robots = Robots.read(
        """
        User-Agent: *
        Disallow: /annonces/achat-maison-
        Disallow: /annonces/achat-maison/cp-
        Disallow: /annonces/achat-appartement/cp-
        Disallow: /annonces/achat-appartement/v-paris/cp-
        Disallow: /annonces/f/
        """,
        "ScoutImmo",
    )
    kinds = frozenset({Kind.HOUSE, Kind.APARTMENT})
    around = TOWNS.within(48.85, 2.35, 12) + TOWNS.within(47.4, 0, 25)
    target = Target(Scope((Zone(kinds, frozenset(town.insee for town in around)),)), TOWNS)
    asked = [address for page in Century21().town_pages(target) for address in page.addresses]
    assert len(asked) > 100
    assert all(robots.allows(address) for address in (*asked, Century21.landmark))


# --- The results ----------------------------------------------------------------


def test_a_page_of_results_is_read_whole():
    found = results()
    first, second = found.leads  # neither the advertisement nor the neighbour
    assert (first.source, first.external_id, first.url) == ("century21", "99001001", HOUSE)
    assert first.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        city="ST HERBLAIN",
        insee="44162",
        price=318_000,
        living_area=104.5,
        rooms=5,
    )
    assert {fact.origin for fact in first.facts} == {Origin.ADDRESS}
    assert second.external_id == "99001002"
    assert (second.known.price, second.known.living_area) == (1_250_000, 236)
    assert found.following == f"{SITE}/annonces/achat-maison/v-st+herblain/page-2/"
    assert found.total == 22


def test_a_text_that_is_cut_and_a_small_picture_never_replace_those_of_the_page():
    first = results().leads[0]
    assert (first.title, first.description, first.photos) == ("", "", ())


@pytest.mark.parametrize(
    ("place", "town"),
    [
        ("PARIS&nbsp;  75011", "75111"),
        ("LYON&nbsp;  69003", "69383"),
        ("ST NAZAIRE&nbsp;  44", "44184"),
        ("ST NAZAIRE&nbsp;  66", "66186"),
        ("STE LUCE SUR LOIRE&nbsp;  44", "44172"),
        ("ANCENIS&nbsp;  44", "44003"),
        ("FOUGERE&nbsp;  49", "49143"),  # a former town. Vendée has another Fougeré
        ("AJACCIO&nbsp;  2A", "2A004"),
        ("AJACCIO&nbsp;  20", "2A004"),
    ],
)
def test_each_home_is_in_the_town_written_beside_it(place, town):
    """Its department, or its postcode, tells apart two towns of the same name."""
    first = results(("ST HERBLAIN&nbsp;  44", place)).leads[0]
    assert [one.insee for one in TOWNS.of(first.known)] == [town]


@pytest.mark.parametrize("place", ["LIEU INVENTE&nbsp;  44", "ST JOSEPH&nbsp;  97", "ST NAZAIRE"])
def test_a_town_that_can_t_be_told_is_not_guessed(place):
    known = results(("ST HERBLAIN&nbsp;  44", place)).leads[0].known
    assert (known.city, known.insee) == (place.partition("&")[0], None)


def test_a_card_says_what_is_for_sale():
    """« Appartement T10 » may have two rooms: this figure is not theirs."""
    flat = results(("Maison à vendre\n", "Appartement T10 à vendre\n")).leads[0].known
    assert (flat.kind, flat.rooms) == (Kind.APARTMENT, 5)
    plot = results(("Maison à vendre\n", "Terrain à vendre\n"), (", 5 pièces", "")).leads[0].known
    assert (plot.kind, plot.land_area, plot.living_area, plot.rooms) == (
        Kind.LAND,
        104.5,
        None,
        None,
    )
    other = results(("Maison à vendre\n", "Divers à vendre\n")).leads[0].known
    assert (other.kind, other.price) == (None, 318_000)


def test_the_last_page_has_no_other_after_it():
    assert results(('aria-label="next"', 'aria-label="prev"')).following is None


@pytest.mark.parametrize(
    ("announced", "total"), [("1 annonce", 1), ("1 022 annonces", 1_022), ("Des annonces", None)]
)
def test_the_site_says_how_many_homes_there_are(announced, total):
    found = results(("22 annonces", announced)).total
    assert (found, type(found)) == (total, type(total))


def test_a_town_where_nothing_is_for_sale_is_an_ordinary_answer():
    """The page shows the neighbours all the same."""
    url = f"{SITE}/annonces/achat-maison/v-mouais/"
    assert results(name="nothing.html", url=url) == Results(leads=(), following=None)


@pytest.mark.parametrize(
    "path",
    [
        "acheter/",
        "annonces/achat-maison/",
        "annonces/achat-maison/d-44_loire_atlantique/",
        "annonces/location-maison/v-nantes/",
    ],
)
def test_an_answer_that_is_not_the_search_of_a_town_is_not_read(path):
    with pytest.raises(PageGoneError):
        results(url=f"{SITE}/{path}")


@pytest.mark.parametrize(
    "path", ["annonces/achat-terrain/v-nantes/", "annonces/achat-immeuble/cpv-75011_paris/page-12/"]
)
def test_any_search_of_a_town_is_read(path):
    assert len(results(url=f"{SITE}/{path}").leads) == 2


@pytest.mark.parametrize("name", ["results.html", "nothing.html"])
def test_results_of_another_shape_are_a_change_of_the_site(name):
    with pytest.raises(SiteChangedError):
        results(("js-the-list-of-properties-", "js-properties-"), name=name)


# --- The page of a home ---------------------------------------------------------


def test_an_address_says_nothing_but_a_number():
    for url in (HOUSE, HOUSE.removesuffix("/")):
        draft = Century21().read_address(url)
        assert (draft.source, draft.external_id, draft.url) == ("century21", "99001001", HOUSE)
        assert draft.facts == ()


@pytest.mark.parametrize(
    "path",
    [
        "trouver_logement/detail_non_publie/99001001/",
        "trouver_logement/detail/99001001/photos/",
        "trouver_logement/detail/",
        "annonces/achat-maison/v-nantes/",
        "",
    ],
)
def test_any_other_address_is_not_a_home(path):
    assert Century21().read_address(f"{SITE}/{path}") is None
    with pytest.raises(PageGoneError):
        read(f"{SITE}/{path}", "house.html")


def test_a_house_is_read_whole():
    draft = read(HOUSE, "house.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        city="NANTES",
        postcode="44300",
        insee="44109",
        price=412_000,
        living_area=131.42,
        land_area=1_345,
        rooms=6,
        bedrooms=3,
        bathrooms=2,
        single_level=True,
        garden=True,
        outdoor_spaces=frozenset({OutdoorSpace.TERRACE}),
        views=frozenset({View.OPEN}),
        parking_spaces=3,
        storage_rooms=frozenset({StorageRoom.BASEMENT}),
        energy_class=EnergyClass.D,
        ghg_class=EnergyClass.B,
        heating=frozenset({Heating.GAS, Heating.WOOD}),
        seller=Seller.PROFESSIONAL,
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert (draft.external_id, draft.url, draft.title) == ("99001001", HOUSE, "")
    assert draft.description.startswith(
        "UNE MAISON INVENTÉE\n\nElle a un jardin, et elle n'existe pas.\nAppelez"
    )
    assert draft.photos == tuple(
        f"{SITE}/imagesBien/s3/202/9999/c21_202_9999_1001_1_INVENTEE-{name}.jpg" for name in "AB"
    )


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="ANGERS",
        postcode="49100",
        insee="49007",
        price=187_500,
        condo_fees=1_152,
        living_area=64.25,
        rooms=3,
        bedrooms=2,
        bathrooms=1,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY}),
        storage_rooms=frozenset({StorageRoom.CELLAR}),
        floor=2,
        lift=True,
        heating=frozenset({Heating.COLLECTIVE, Heating.ELECTRIC}),
        year_built=1972,
        seller=Seller.PROFESSIONAL,
    )
    assert (draft.external_id, draft.photos) == ("9900200311", ())


def test_a_plot_has_an_area_of_land_and_no_other():
    plot = ("Maison à vendre </span>", "Terrain à vendre </span>"), (" 6 pièces - 131,42", " 900")
    known = read(HOUSE, "house.html", *plot).known
    assert (known.kind, known.land_area, known.living_area) == (Kind.LAND, 1_345, None)
    known = read(HOUSE, "house.html", *plot, ("Surface terrain", "Surface totale")).known
    assert known.land_area == 900


def test_a_building_has_the_area_of_its_title():
    building = ("Maison à vendre </span>", "Immeuble à vendre </span>"), ("6 pièces - ", "")
    known = read(HOUSE, "house.html", *building).known
    assert (known.kind, known.living_area, known.rooms) == (Kind.BUILDING, 131.42, None)


def test_a_rental_is_not_for_sale():
    rental = ("Maison à vendre </span>", "Maison à louer </span>")
    assert read(HOUSE, "house.html", rental).known.transaction is Transaction.RENT


def test_the_town_is_known_without_its_postcode():
    known = read(HOUSE, "house.html", ("NANTES (44300)", "NANTES")).known
    assert (known.city, known.postcode, known.insee) == ("NANTES", None, "44109")


def test_a_list_that_misses_rooms_does_not_count_the_bedrooms():
    """Some only name those of the ground floor, or « Maison (131 m2) »."""
    known = read(HOUSE, "house.html", ("(42,3 m", "(12,3 m")).known
    assert (known.rooms, known.bedrooms, known.bathrooms) == (6, None, None)
    known = read(HOUSE, "house.html", ("hambre", "ièce"), ("Suite", "Pièce")).known
    assert (known.bedrooms, known.bathrooms) == (None, 2)


@pytest.mark.parametrize("name", ["Salle de bains", "SALLE D'EAU 2", "Salle de douche"])
def test_a_bathroom_has_several_names(name):
    known = read(HOUSE, "house.html", ("Salle à manger", name)).known
    assert known.bathrooms == 3


def test_the_fees_of_a_month_make_those_of_a_year():
    yearly = ("Charges courantes par an", "Budget")
    assert read(FLAT, "flat.html", yearly).known.condo_fees == 95 * 12
    monthly = ("Charges / mois", "Charges")  # of what period?
    assert read(FLAT, "flat.html", yearly, monthly).known.condo_fees is None


@pytest.mark.parametrize(
    ("room", "storage"),
    [
        ("Cave", StorageRoom.CELLAR),
        ("SOUS SOL", StorageRoom.BASEMENT),
        ("Grenier", StorageRoom.ATTIC),
    ],
)
def test_a_storage_room_may_only_be_among_the_rooms(room, storage):
    known = read(HOUSE, "house.html", ("Salle à manger", room), ("(42,3 m", "(12,3 m")).known
    assert storage in known.storage_rooms
    assert known.bedrooms is None, "the list misses some rooms, not this one"


NO_PLACES = [("Garage", "Cour"), ("Parking exterieur", "Rue")]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ([("Parking exterieur", "Box fermé")], (3, None)),
        ([("2 place(s)", "")], (None, True)),  # one place, and nobody counted the others
        ([("Garage", "Parking couvert"), ("place(s)", "")], (None, True)),
        ([*NO_PLACES, ("Double vitrage,", "Double garage,")], (2, None)),
        ([("Double vitrage,", "Garage,")], (3, None)),  # named again, without its number
        (NO_PLACES, (None, None)),
        ([*NO_PLACES, ("Double vitrage,", "Garage à vélos,")], (None, None)),
        ([*NO_PLACES, ("Salle à manger", "Garage")], (None, True)),  # among the rooms
        ([*NO_PLACES, ("Salle à manger", "Garage 2")], (None, True)),
        ([*NO_PLACES, ("Salle à manger", "Garage à vélos")], (None, None)),
        ([("Salle à manger", "Garage")], (3, None)),  # it is one of the three
    ],
)
def test_garages_and_parking_spaces_are_counted_together(changes, expected):
    known = read(HOUSE, "house.html", *changes).known
    assert (known.parking_spaces, known.parking) == expected


@pytest.mark.parametrize(
    ("said", "fact", "value"),
    [
        ("Jardin et cour", "garden", True),
        ("Jardin d'hiver", "garden", None),
        ("Cour", "garden", None),
    ],
)
def test_a_garden_is_not_any_word_that_begins_like_it(said, fact, value):
    known = read(HOUSE, "house.html", ("<p>Jardin</p>", f"<p>{said}</p>")).known
    assert getattr(known, fact) == value


@pytest.mark.parametrize(
    ("said", "fact", "value"),
    [
        ("Piscine", "pool", True),
        ("Loggia", "outdoor_spaces", {OutdoorSpace.TERRACE, OutdoorSpace.LOGGIA}),
        ("Balcon", "outdoor_spaces", {OutdoorSpace.TERRACE, OutdoorSpace.BALCONY}),
        ("Sans vis-à-vis", "views", {View.OPEN, View.NOT_OVERLOOKED}),
        ("Cave", "storage_rooms", {StorageRoom.BASEMENT, StorageRoom.CELLAR}),
        ("Grenier", "storage_rooms", {StorageRoom.BASEMENT, StorageRoom.ATTIC}),
    ],
)
def test_what_the_home_has_is_named_with_others(said, fact, value):
    known = read(HOUSE, "house.html", ("Double vitrage, ", f"Double vitrage, {said}, ")).known
    assert getattr(known, fact) == value


@pytest.mark.parametrize(
    ("letter", "energy", "climate"),
    [
        ("A", "#00a06d", "#a4dbf8"),
        ("B", "#52b153", "#8cb4d3"),
        ("C", "#a5cc74", "#7792b1"),
        ("D", "#f4e70f", "#606f8f"),
        ("E", "#f0b40f", "#4d5271"),
        ("F", "#eb8235", "#393551"),
        ("G", "#d7221f", "#281b35"),
    ],
)
def test_the_classes_are_those_of_the_arrows_with_a_dark_edge(letter, energy, climate):
    """A drawing shows the seven arrows, each in its colour."""
    known = read(
        HOUSE,
        "house.html",
        ("#1d1d1b", "#fff"),
        (f'"fill:{energy}"', f'"fill:{energy}"/><path style="fill:#1d1d1b"'),
        (f'"fill:{climate}"', f'"fill:{climate}"/><path style="fill:#1d1d1b"'),
    ).known
    assert (known.energy_class, known.ghg_class) == (letter, letter)


def test_a_drawing_that_marks_no_arrow_gives_no_class():
    """Its captions have the colours of the arrows, and other lines are dark."""
    known = read(
        HOUSE,
        "house.html",
        ('d="M103 141"/><path style="fill:#1d1d1b"', '/><path style="fill:#fff"'),
        ('d="M23 121"/><path style="fill:#1d1d1b"', '/><path style="fill:#fff"'),
    ).known
    assert (known.energy_class, known.ghg_class) == (None, None)


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize("label", ["Vendu", "VENDUE", "Sous compromis", "Sous offre"])
def test_a_banner_may_say_that_a_home_can_no_longer_be_bought(label):
    with pytest.raises(SoldError):
        read(HOUSE, "house.html", ('ml-1">Exclusivité', f'ml-1">{label}'))


def test_other_words_do_not_make_a_home_sold():
    """« Vendu loué » is still for sale, and an agent boasts of what was sold nearby."""
    text = ("UNE MAISON INVENTÉE", "VENDU DANS VOTRE QUARTIER")
    neighbour = ('banner"><span>Exclusivité', 'banner"><span>Vendu')
    assert read(HOUSE, "house.html", text, neighbour).known.price == 412_000
    label = ('ml-1">Exclusivité', 'ml-1">Vendu loué')
    assert read(HOUSE, "house.html", label).known.price == 412_000


@pytest.mark.parametrize(
    "change",
    [
        ("c-the-property-abstract__price ", "c-the-price "),
        ("<h1>", '<p class="title">'),
        ('<span class="tw-block', '<div class="tw-block'),
        ('</span><span class="tw-block', "<br><i"),  # the three lines of the title in one
    ],
)
def test_a_page_of_another_shape_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(HOUSE, "house.html", change)


def test_what_a_page_no_longer_has_is_only_missing():
    draft = read(
        HOUSE,
        "house.html",
        ("c-the-breadcrumb-trail", "trail"),
        ("js-the-detail-images-slides-item", "slide"),
        ("c-the-property-detail-", "detail-"),
        ("c-the-dpe-ges-new-", "drawing-"),
    )
    assert (draft.description, draft.photos) == ("", ())
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        city="NANTES",
        insee="44109",
        price=412_000,
        living_area=131.42,
        rooms=6,
        seller=Seller.PROFESSIONAL,
    )


def test_a_title_may_not_give_the_size_of_the_home():
    size = '<span class="tw-block c-text-theme-heading-1"> 6 pièces - 131,42&nbsp;m<sup>2</sup>'
    known = read(HOUSE, "house.html", (f"{size}</span>", "")).known
    assert (known.kind, known.city, known.price) == (Kind.HOUSE, "NANTES", 412_000)
    assert (known.living_area, known.rooms) == (None, None)


def test_what_makes_no_sense_is_left_out():
    known = read(
        FLAT,
        "flat.html",
        ("187 500&nbsp;€", "Nous consulter"),
        (" 3 pièces - 64,25&nbsp;m<sup>2</sup>", " à préciser"),
        ("&nbsp;2<sup>ème</sup>", "&nbsp;dernier"),
        ("Collectif radiateur electricité", "Radiateurs"),
        ("&nbsp;1972", "&nbsp;ancienne"),
        ("1 152,0 €", "à définir"),
        ("95 €", "?"),
    ).known
    assert (known.price, known.living_area, known.rooms, known.floor) == (None,) * 4
    assert (known.heating, known.year_built, known.condo_fees) == (None,) * 3
    assert (known.city, known.bedrooms) == ("ANGERS", 2)
