"""Finding the homes for sale on the site of an agency that nobody described to Scout.

All these sites are invented. Two are whole, in ``tests/fixtures/generic/``.
"""

import asyncio
import gc
import time
from html import escape
from pathlib import Path

import pytest

from scout.core.agency import Clues
from scout.core.errors import (
    DailyLimitError,
    PageClosedError,
    PageGoneError,
    SiteChangedError,
    SiteRefusedError,
    SiteUnreachableError,
    SoldError,
)
from scout.core.geo import load_towns
from scout.core.listing import Channel, Kind, ListingDraft, Origin
from scout.core.scope import Scope, Zone
from scout.core.state import SourceInfo
from scout.search.local import generic
from scout.search.local.generic import Generic, GenericSource
from scout.search.sources.base import GONE, Page, Target
from scout.search.sources.text import facts
from tests.patience import in_time

SITES = Path(__file__).parents[2] / "fixtures" / "generic"
HOME = "https://www.agence.example/"
INFO = SourceInfo(key="agence.example", label="Agence", home=HOME, kinds=frozenset(Kind))

HOUSE = "243000 112 Nantes"
SOLD = SoldError("Vendue.")
RENTED = PageGoneError("À louer.")
ODD = SiteChangedError("Illisible.")
CLOSED = PageClosedError("Fermée aux robots.")

FOUR = ("maison-nantes-1204", "appartement-reze-1198", "terrain-vertou-1187", "villa-orvault-987")


@pytest.fixture(autouse=True)
def pages_say_little(monkeypatch):
    """Reading the page of a listing has tests of its own. Here it says « 243000 112 Nantes »,
    then its description."""

    def read_any(page, *, source, external_id):
        fields, _, description = page.text.partition(" | ")
        price, area, city = (None if word == "-" else word for word in fields.split())
        return ListingDraft(
            source=source,
            external_id=external_id,
            channel=Channel.SITE,
            url=page.url,
            description=description or None,
            facts=facts(Origin.FIELD, price=price, living_area=area, city=city),
        )

    monkeypatch.setattr(generic, "read_any", read_any)


class Site:
    """Stands for the door: what it has at each address, and what it was asked for.

    Any page that a test says nothing about is that of a house for sale: opening the wrong one
    is never forgiven.
    """

    def __init__(self, held=None, *, else_=HOUSE):
        self.held = {HOME + name: answer for name, answer in (held or {}).items()}
        self.else_ = else_
        self.files, self.lists, self.pages = [], [], []

    def _answer(self, url, asked, missing):
        assert url.startswith(HOME)
        asked.append(url.removeprefix(HOME))
        answer = self.held.get(url, missing)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def file(self, url):
        return self._answer(url, self.files, ODD).encode()

    async def results(self, url):
        return Page(url, self._answer(url, self.lists, RENTED))

    async def page(self, url):
        return Page(url, self._answer(url, self.pages, self.else_))

    def results_left(self):
        return 150

    @property
    def asked(self):
        return len(self.files) + len(self.lists) + len(self.pages)


def site_map(*names, of="url"):
    root = {"url": "urlset", "sitemap": "sitemapindex"}[of]
    entries = "".join(f"<{of}><loc>{HOME}{escape(name)}</loc></{of}>" for name in names)
    return f'<{root} xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</{root}>'


def html(*links):
    """Links: « /biens/ Nos biens à vendre » is an address, then the words that lead there."""
    pairs = (link.partition(" ") for link in links)
    return "".join(f'<p><a href="{url}">{words or "Voir"}</a></p>' for url, _, words in pairs)


def under(folder, names=FOUR):
    return [f"{folder}/{name}" for name in names]


def homes(folder, names=FOUR):
    """The same, as links."""
    return [f"/{name}" for name in under(folder, names)]


def look(site, *links):
    """``links``: those of the home page."""
    return asyncio.run(Generic().look(INFO, Page(HOME, html(*links)), site))


def mapped(*names, **others):
    """A site with nothing but a site map."""
    return Site({"sitemap.xml": site_map(*names)}, **others)


def source_of(*shapes, **clues):
    return GenericSource(INFO, Clues(shapes=shapes, **clues))


def survey(site, clues):
    around_nantes = Scope((Zone(frozenset(Kind), frozenset({"44109"})),))
    target = Target(around_nantes, load_towns(), local=True)
    return asyncio.run(Generic().source(INFO, clues).discover(target, site))


def names(result):
    return [lead.external_id for lead in result.leads]


# --- Two whole sites --------------------------------------------------------------


def text_of(name):
    return (SITES / name).read_text(encoding="utf-8")


def test_a_site_with_a_map():
    site = Site(
        {
            "robots.txt": text_of("avec-plan/robots.txt"),
            "sitemap_index.xml": text_of("avec-plan/sitemap_index.xml"),
            "property-sitemap.xml": text_of("avec-plan/property-sitemap.xml"),
            "a-vendre/": text_of("avec-plan/a-vendre.html"),
        }
    )
    home = Page(HOME, text_of("avec-plan/accueil.html"))
    clues = asyncio.run(Generic().look(INFO, home, site))
    assert clues == Clues(maps=(f"{HOME}property-sitemap.xml",), shapes=("/property/*",))
    # Neither the articles, nor « Vendre », nor the fees.
    assert site.files == ["robots.txt", "sitemap_index.xml", "property-sitemap.xml"]
    assert site.lists == ["a-vendre/"]
    assert site.pages == ["property/longere-et-son-verger/", "property/appartement-t3-avec-balcon/"]

    result = survey(site, clues)
    assert names(result) == [
        "property/maison-familiale-quatre-chambres",
        "property/appartement-t3-avec-balcon",
        "property/longere-et-son-verger",
    ]
    assert result.listed == 4  # the plot is in Carquefou, and nobody asked for that town


def test_a_site_without_a_map():
    listed = [f"r16-i{number}-acheter.html" for number in (1, 2, 3)]
    site = Site(
        {
            **{name: text_of(f"sans-plan/{name}") for name in listed},
            "b1187-u5-parking-angers.html": RENTED,
        }
    )
    home = Page(HOME, text_of("sans-plan/accueil.html"))
    clues = asyncio.run(Generic().look(INFO, home, site))
    assert clues == Clues(lists=(HOME + listed[0],), shapes=("/b#-*.html",))
    assert site.lists == [listed[0], "r18-i1-ventes-realisees.html"]

    # « 2 » leads to « r16-i2 », in the way of this site.
    assert names(survey(site, clues)) == ["0987", "1149", "1160", "1187", "1198", "1204"]
    assert site.lists[2:] == listed


# --- Its site maps ----------------------------------------------------------------


def test_robots_txt_says_where_the_maps_are():
    rules = f"User-agent: *\nDisallow:\nSitemap: {HOME}pages.xml\nsitemap:{HOME}biens.xml\n"
    site = Site({"robots.txt": rules, "biens.xml": site_map(*under("annonces"))})
    assert look(site).maps == (f"{HOME}biens.xml",)
    assert site.files == ["robots.txt", "biens.xml"]


@pytest.mark.parametrize("name", ["sitemap.xml", "sitemap_index.xml", "wp-sitemap.xml"])
def test_without_a_word_of_robots_txt_the_usual_names_are_tried(name):
    site = Site({name: site_map(*under("annonces"))})
    assert look(site).maps == (HOME + name,)
    assert site.files[-1] == name


@pytest.mark.parametrize("body", [ODD, CLOSED, "<html>Page introuvable</html>", "<urlset"])
def test_a_map_that_can_t_be_read_is_only_one_less(body):
    held = {"sitemap.xml": body, "wp-sitemap.xml": site_map(*under("annonces"))}
    assert look(Site(held)).maps == (f"{HOME}wp-sitemap.xml",)


def test_only_the_files_that_speak_of_homes_are_opened():
    index = site_map(
        "post-sitemap.xml", "annonce_type-sitemap.xml", "annonce-sitemap.xml", of="sitemap"
    )
    held = {"sitemap.xml": index, "annonce-sitemap.xml": site_map(*under("annonces"))}
    site = Site(held)
    assert look(site).maps == (f"{HOME}annonce-sitemap.xml",)
    assert site.files == ["robots.txt", "sitemap.xml", "annonce-sitemap.xml"]


def test_the_files_that_were_not_opened_are_read_too_later():
    """Three are enough to learn, and a large agency has a dozen."""
    files = [f"annonce-sitemap{number}.xml" for number in range(1, 7)]
    held = {name: site_map(*under(f"annonces/{name[-5]}")) for name in files}
    site = Site({"sitemap.xml": site_map("page-sitemap.xml", *files, of="sitemap"), **held})
    assert look(site).maps == tuple(HOME + name for name in files)
    assert site.files == ["robots.txt", "sitemap.xml", *files[:3]]


def test_an_index_without_end_is_cut():
    """What is kept goes to the database, and a survey refuses more than 500 files."""
    files = [f"annonces-{number}.xml" for number in range(600)]
    held = {"sitemap.xml": site_map(*files, of="sitemap"), files[0]: site_map(*under("annonces"))}
    assert len(look(Site(held)).maps) == 500


def test_a_map_named_twice_is_kept_once():
    index = site_map("biens-1.xml", "biens-2.xml", of="sitemap")
    rules = f"Sitemap: {HOME}sitemap.xml\nSitemap: {HOME}sitemap_index.xml"
    held = {"biens-1.xml": site_map(*under("biens")), "biens-2.xml": ODD}
    site = Site({"robots.txt": rules, "sitemap.xml": index, "sitemap_index.xml": index, **held})
    assert look(site).maps == (f"{HOME}biens-1.xml", f"{HOME}biens-2.xml")


def test_a_map_without_a_home_is_not_kept():
    index = site_map("biens-vendus.xml", "biens.xml", of="sitemap")
    held = {"biens-vendus.xml": site_map(*under("vendu")), "biens.xml": site_map(*under("biens"))}
    assert look(Site({"sitemap.xml": index, **held})).maps == (f"{HOME}biens.xml",)


def test_a_map_of_the_site_that_the_agency_had_before_is_not_kept():
    held = site_map(*under("annonces")).replace("agence.example", "ancienne.example")
    site = Site({"sitemap.xml": held, "acheter": html(*homes("annonces"))})
    clues = look(site, "/acheter Acheter")
    assert clues == Clues(lists=(f"{HOME}acheter",), shapes=("/annonces/*-#",))


def test_a_map_that_says_http_is_read_as_https():
    """The door opens nothing else, and the addresses of the lists say ``https``."""
    held = site_map(*under("annonces")).replace("https:", "http:")
    site = Site({"robots.txt": f"Sitemap: {HOME}biens.xml", "biens.xml": held})
    assert look(site).maps == (f"{HOME}biens.xml",)
    assert all(name.startswith("annonces/") for name in site.pages)


# --- Its lists --------------------------------------------------------------------


def lists_asked(*links):
    site = Site(else_=ODD)
    look(site, *links)
    return site.lists


def test_the_most_promising_lists_first_and_three_at_most():
    links = [
        "/a Biens",
        "/b Acheter",
        "/c Nos biens à vendre",
        "/d Vente",
        "/e/f Toutes nos ventes",
    ]
    assert lists_asked(*links) == ["c", "b", "d"]


@pytest.mark.parametrize(
    "link",
    [
        "/ Nos biens à vendre",  # already there
        "/contact Nous contacter",
        "/vendre Vendre",
        "/x Vendre son bien",
        "/a-louer Nos biens",
        "/vendu Nos biens",
        "/x Honoraires de vente",
        "/conseils/acheter Nos conseils pour acheter",
        "/x Découvrez dans ce dossier tout ce qui change pour acheter cette année",
        "/vente/maison-5-pieces Une maison à vendre",
        "/programmes-neufs Acheter dans le neuf",
    ],
)
def test_what_is_not_a_list_of_homes_for_sale(link):
    assert lists_asked(link) == []


def test_a_list_that_is_gone_is_only_one_less():
    held = {"a-vendre": CLOSED, "nos-ventes": html(*homes("annonces"))}
    links = [
        "/a-vendre Nos biens à vendre",
        "/acheter Tous nos biens à acheter",
        "/nos-ventes Ventes",
    ]
    site = Site(held)
    assert look(site, *links).lists == (f"{HOME}nos-ventes",)
    assert site.lists == ["a-vendre", "acheter", "nos-ventes"]


# --- What is worth opening ----------------------------------------------------------

COINED = ("bords-de-loire", "coup-de-coeur", "vue-sur-mer", "sous-les-toits", "au-calme")
NUMBERED = tuple(f"{name}-{number}" for number, name in enumerate(COINED, 1204))
HOUSES = tuple(f"maison-{name}" for name in COINED)


@pytest.mark.parametrize(
    ("folder", "found"),
    [
        ("biens", COINED),
        ("ventes", COINED),
        ("selection", HOUSES),
        ("selection", NUMBERED),
    ],
)
def test_five_addresses_and_one_sign_that_they_are_homes(folder, found):
    assert look(mapped(*under(folder, found))) is not None
    assert look(mapped(*under(folder, found[:4]))) is None  # too few to try
    assert look(mapped(*under("selection", COINED))) is None  # and no sign at all


def test_two_prices_are_enough():
    shown = ["/selection/au-calme Nantes 243 000 €", "/selection/vue-sur-mer Pornic 312 000 €"]
    site = Site({"acheter": html(*shown)})
    assert look(site, "/acheter Acheter").shapes == ("/selection/*",)
    unpriced = Site({"acheter": html(*(link.replace("€", "") for link in shown))})
    assert look(unpriced, "/acheter Acheter") is None


@pytest.mark.parametrize("folder", ["blog", "actualites", "villes", "nos-agents", "programmes"])
def test_articles_towns_and_agents_are_never_opened(folder):
    site = mapped(*(f"{folder}/maison-{number}" for number in range(1204, 1234)))
    assert look(site) is None
    assert site.pages == []


def test_the_pages_of_towns_come_after_the_homes():
    """« maison/nantes-44000 »: a postcode is no sign of a home."""
    towns = [f"acheter/maison/{name}-44{number}00" for number in range(9) for name in ("a", "b")]
    found = [f"acheter/maison/nantes/{number}" for number in range(1204, 1209)]
    assert look(mapped(*towns, *found)).shapes == ("/acheter/*/*/#",)


def test_a_page_alone_of_its_kind_is_no_listing():
    """« 12 biens à vendre à Nantes » shows the price and the area of the first of them."""
    site = Site()
    assert look(site, "/nos-biens-a-vendre Une maison à 243 000 €") is None
    assert site.pages == []


def test_the_largest_family_first_among_equals():
    few, many = under("biens", COINED), under("annonces", [f"{name}-a" for name in COINED + FOUR])
    assert look(mapped(*few, *many)).shapes == ("/annonces/*",)


# --- Which listings are opened -------------------------------------------------------


def test_two_listings_read_in_full_are_enough():
    site = mapped(*under("annonces"))
    assert look(site) is not None
    assert len(site.pages) == 2


def test_a_home_at_two_addresses_is_one_home():
    site = mapped(*under("annonces"), "index.php/annonces/maison-nantes-1204")
    assert look(site) is not None
    assert site.pages == ["annonces/maison-nantes-1204", "annonces/appartement-reze-1198"]


def test_what_the_lists_show_comes_before_the_home_page():
    """Which often boasts of the homes it sold."""
    boasts, shown = homes("annonces", NUMBERED), homes("annonces")
    held = {name: SOLD for name in under("annonces", NUMBERED)}
    site = Site({"acheter": html(*shown), **held})
    assert look(site, "/acheter Acheter", *boasts) is not None
    assert site.pages == ["annonces/maison-nantes-1204", "annonces/villa-orvault-987"]


def test_both_ends_of_a_list_are_tried():
    """Its new programmes first, or its homes sold last."""
    programmes = [f"residence-{number}" for number in range(30)]
    held = {name: RENTED for name in under("annonces", programmes)}
    site = Site({"acheter": html(*homes("annonces", (*programmes, *FOUR))), **held})
    assert look(site, "/acheter Acheter") is not None
    assert len(site.pages) == 4


@pytest.mark.parametrize("answer", ["- 112 Nantes", "243000 - Nantes", "243000 112 -"])
def test_a_listing_without_a_price_an_area_or_a_town_proves_nothing(answer):
    site = mapped(*under("annonces"), else_=answer)
    assert look(site) is None
    assert len(site.pages) == 2


@pytest.mark.parametrize("words", ["Maison de 112 m² avec jardin.", "Appt 47m2, balcon"])
def test_an_area_in_the_description_is_enough(words):
    """No fact is taken from it, but no other page of the site speaks of m²."""
    site = mapped(*under("annonces"), else_=f"243000 - Nantes | {words}")
    assert look(site) is not None
    assert len(site.pages) == 2


def test_a_description_without_an_area_proves_nothing():
    words = "Maison à 12 km de Nantes, 3 chambres, 2 minutes du bourg."
    assert look(mapped(*under("annonces"), else_=f"243000 - Nantes | {words}")) is None


def test_one_listing_that_can_t_be_read_among_others_is_forgiven():
    held = {under("annonces")[0]: ODD}
    site = Site({"sitemap.xml": site_map(*under("annonces")), **held})
    assert look(site) is not None
    assert len(site.pages) == 3


def test_the_only_home_for_sale_is_enough():
    held = {name: SOLD for name in under("annonces")[1:]}
    site = Site({"sitemap.xml": site_map(*under("annonces")), **held})
    assert look(site) is not None
    assert len(site.pages) == 4


def test_a_single_one_is_not_enough_when_another_can_t_be_read():
    held = {name: ODD for name in under("annonces")[1:]}
    assert look(Site({"sitemap.xml": site_map(*under("annonces")), **held})) is None


@pytest.mark.parametrize(("answer", "opened"), [(ODD, 2), (SOLD, 4), (RENTED, 4), (CLOSED, 4)])
def test_a_family_that_leads_nowhere_is_left_for_the_next(answer, opened):
    wrong = under("biens", [f"{name}-{number}" for number in range(9) for name in FOUR])
    site = Site(
        {"sitemap.xml": site_map(*wrong, *under("offres")), **{name: answer for name in wrong}}
    )
    assert look(site).shapes == ("/offres/*-#",)
    assert [name.partition("/")[0] for name in site.pages] == ["biens"] * opened + ["offres"] * 2


def test_never_more_than_ten_listings_and_eighteen_requests():
    folders = [f"biens-{letter}" for letter in "abcdefgh"]
    files = {f"annonces-{n}.xml": site_map(*(p for f in folders for p in under(f))) for n in "123"}
    index = site_map(*files, of="sitemap")
    lists = [f"/acheter/{letter} Nos biens à vendre" for letter in "abcde"]
    site = Site({"robots.txt": f"Sitemap: {HOME}i.xml", "i.xml": index, **files}, else_=ODD)
    assert look(site, *lists) is None
    assert (len(site.files), len(site.lists), len(site.pages)) == (5, 3, 10)


@pytest.mark.parametrize("error", [SiteRefusedError, SiteUnreachableError, DailyLimitError])
@pytest.mark.parametrize("name", ["sitemap.xml", "acheter", "annonces/maison-nantes-1204"])
def test_trouble_with_the_whole_site_is_told(error, name):
    held = {"sitemap.xml": site_map(*under("annonces")), "acheter": "", name: error("Non.")}
    with pytest.raises(error):
        look(Site(held), "/acheter Acheter")


# --- Which sites have none -----------------------------------------------------------


@pytest.mark.parametrize("words", ["Constructeur de maisons", "Promoteur immobilier à Nantes"])
@pytest.mark.parametrize("tag", ["<title>{}</title>", '<meta name="description" content="{}">'])
def test_a_builder_sells_houses_that_do_not_exist(tag, words):
    site = mapped(*under("annonces"))
    home = Page(HOME, tag.format(words) + html(*homes("annonces")))
    assert asyncio.run(Generic().look(INFO, home, site)) is None
    assert site.asked == 0


@pytest.mark.parametrize(
    "folder", ["location", "a-louer", "appartements-location", "biens-vendus", "loue", "bureaux"]
)
def test_a_site_without_a_home_for_sale(folder):
    site = mapped(*under(folder))
    assert look(site, *homes(folder)) is None
    assert site.pages == []


@pytest.mark.parametrize("answer", [SOLD, RENTED])
def test_a_site_where_all_is_sold_or_rented(answer):
    assert look(mapped(*under("annonces"), else_=answer)) is None


def test_a_home_page_that_is_empty_without_its_scripts():
    assert asyncio.run(Generic().look(INFO, Page(HOME, "<div id=app></div>"), Site())) is None


# --- The shape of an address ----------------------------------------------------------


def shape_of(*found):
    (shape,) = look(mapped(*found)).shapes
    return shape


@pytest.mark.parametrize(
    ("example", "shape"),
    [
        ("annonces/{name}-{number}", "/annonces/*-#"),
        ("annonces/{name}-{number}/", "/annonces/*-#"),
        ("annonces/{number}-{name}", "/annonces/#-*"),
        ("annonces/{name}/{number}", "/annonces/*/#"),
        ("annonces/{name},vm{number}", "/annonces/*,#"),
        ("acheter/{number}B12_{name}.html", "/acheter/#_*.html"),
        ("fr/ventes/{name}+{number}", "/fr/ventes/*+#"),
        ("acheter/bien/{name}-{number}", "/acheter/bien/*-#"),
        ("acheter/nantes/{name}-{number}", "/acheter/*/*-#"),
        ("bien.php?page=fiche&id_bien={number}", "/bien.php?id_bien"),
        ("vente-maison-{name}-{number}", "/vente-@-*-#"),
        ("b{number}-u5-maison-{name}.html", "/b#-*.html"),
        ("{number}-{name}-maison", "/#-*"),
    ],
)
def test_the_shape_and_the_place_of_the_reference(example, shape):
    towns = ("nantes", "reze", "vertou", "orvault", "coueron")
    found = [example.format(name=name, number=1204 + n * 7) for n, name in enumerate(towns)]
    assert shape_of(*found) == shape
    # A home that nobody had seen the day Scout looked at this site.
    lead = source_of(shape).read_address(
        HOME + example.format(name="terrain-basse-goulaine", number=2350)
    )
    assert "2350" in lead.external_id


@pytest.mark.parametrize(
    "endings",
    [
        ("44000", "44100", "44200", "44300", "44400"),  # postcodes
        ("2", "3", "2", "3", "4"),  # rooms
        ("rez-de-jardin", "balcon", "terrasse", "jardin", "12"),  # only one has a number
    ],
)
def test_other_figures_are_no_reference(endings):
    found = [f"annonces/{name}-{ending}" for name, ending in zip(COINED, endings, strict=True)]
    assert shape_of(*found) == "/annonces/*"


def test_a_reference_may_look_like_the_code_of_a_town():
    """62535 is the INSEE code of a town, and the postcode of none."""
    found = [f"annonces/maison-{number}" for number in range(62530, 62540)]
    assert shape_of(*found) == "/annonces/*-#"


def test_three_addresses_are_too_few_to_find_a_reference():
    found = [f"annonces/maison-a-nantes-{number}" for number in (3, 5, 4)]
    assert shape_of(*found) == "/annonces/*"


def test_homes_with_their_reference_elsewhere_are_not_lost():
    """Nine in ten end with it. Scout would no longer see the others."""
    last = [f"annonces/maison-{number}" for number in range(100, 180)]
    middle = [f"annonces/ref-{number}-maison" for number in range(180, 190)]
    assert shape_of(*last, *middle) == "/annonces/*"
    assert shape_of(*last, *(f"annonces/maison_{number}" for number in range(9))) == "/annonces/*"
    assert shape_of(*last, "annonces/alerte-54-mail") == "/annonces/*-#"  # one is no matter
    assert shape_of(*last, *(f"annonces/{name}" for name in COINED)) == "/annonces/*-#"


def test_a_home_written_in_two_ways_has_one_reference():
    """Its list says « /annonces/maison-1204 » and its map « /annonces/maison-1204/ »."""
    found = [f"annonces/maison-{number}{end}" for number in range(1204, 1214) for end in ("", "/")]
    assert shape_of(*found) == "/annonces/*-#"


def test_index_php_makes_no_other_home():
    """« /index.php/annonces/maison-1204 » and « /annonces/maison-1204 » are the same page."""
    starts, numbers = ("", "index.php/"), range(1204, 1214)
    found = [f"{start}annonces/maison-{number}" for number in numbers for start in starts]
    assert shape_of(*found) == "/annonces/*-#"
    source = source_of("/annonces/*")
    first, second = (source.read_address(f"{HOME}{one}") for one in found[:2])
    assert first.external_id == second.external_id == "annonces/maison-1204"
    assert source.read_address(f"{HOME}index.php/annonces/location-maison-1204") is None


def test_homes_of_every_kind_make_one_family():
    found = [f"vente-{kind}/{name}" for kind in ("maison", "appartement", "t3") for name in COINED]
    assert shape_of(*found) == "/vente-@/*"
    assert source_of("/vente-@/*").read_address(f"{HOME}vente-longere/a-renover")


def test_the_same_homes_in_another_language_are_left_aside():
    found = [f"{language}/{name}" for language in ("en", "es", "fr") for name in under("biens")]
    site = mapped(*found)
    assert look(site).shapes == ("/fr/biens/*-#",)


@pytest.mark.parametrize("name", ["biens/*-@", "biens/%23-%3F", "%2A/%40/%3F-12"])
def test_an_address_made_to_look_like_a_shape_is_left_aside(name):
    site = mapped(*(f"{name}{number}" for number in range(9)))
    assert look(site) is None
    assert site.pages == []


# --- What an address says --------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "annonces",
        "annonces/",
        "annonces/" + "maison-" * 60,  # far too long to be true
        "annonces/page/2",
        "annonces/p2.html",
        "annonces/nantes/maison",
        "blog/maison",
        "annonces/location-maison-nantes",
        "annonces/maison-a-louer-nantes",
        "annonces/vendu-maison-nantes",
        "annonces/1204-vendue-maison-nantes",
        "annonces/loue-studio-nantes",
        "annonces/maison-vendu-44190-clisson-ref-14619",
        "annonces/14619-belle-maison-vendue",
        "annonces/maison-vendue-par-nos-soins-clisson",
        "annonces/appartement-location-44000-nantes",
        "annonces/sous-compromis-maison-nantes",
        "annonces/vente-local-commercial-nantes",
        "annonces/garage-nantes",
        "annonces/fonds-de-commerce-nantes",
        "annonces/murs-commerciaux-nantes",
        "annonces/immobilier-d-entreprise-nantes",
        "annonces/programme-neuf-nantes",
    ],
)
def test_an_address_that_is_not_that_of_a_home_for_sale(name):
    assert source_of("/annonces/*").read_address(HOME + name) is None


@pytest.mark.parametrize(
    "name",
    [
        "annonces/maison-proche-commerces",
        "annonces/appartement-avec-garage",
        "annonces/immeuble-loue",
        "annonces/appartement-loue-44000-nantes",
        "annonces/appartement-vendu-loue-44000-nantes",
        "annonces/maison-vendue-avec-ses-meubles-44190-clisson",
        "annonces/maison-louvigne-de-bais-35680",
        "annonces/maison-rue-du-vendu-44190-clisson",
        "annonces/maison-la-vendue-mignot-10800",
        "annonces/maison-murs-erigne",
        "annonces/murs-erigne-maison-avec-jardin",
        "annonces/VENTE-MAISON-REZE",
        "annonces/m%C3%BBrier-et-tilleul/",
    ],
)
def test_an_address_that_may_be_that_of_a_home_for_sale(name):
    assert source_of("/annonces/*").read_address(HOME + name)


@pytest.mark.parametrize(
    ("folder", "accepted"), [("vente-location", True), ("location-vente", False)]
)
def test_a_folder_for_sales_and_rentals(folder, accepted):
    source = source_of(f"/{folder}/*")
    assert bool(source.read_address(f"{HOME}{folder}/vente-maison-nantes")) is accepted
    assert source.read_address(f"{HOME}{folder}/location-maison-nantes") is None


def test_the_reference_outlives_the_words_around_it():
    source = source_of("/annonces/*-#", "/bien.html?ref")
    before = source.read_address(f"{HOME}annonces/maison-nantes-1204/")
    after = source.read_address(f"{HOME}annonces/baisse-de-prix-maison-a-nantes-1204")
    assert before.external_id == after.external_id == "1204"
    assert source.read_address(f"{HOME}bien.html?lang=fr&ref=88").external_id == "88"
    assert source.read_address(f"{HOME}bien.html?lang=fr") is None


def test_without_a_reference_the_address_is_the_name():
    lead = source_of("/annonces/*").read_address(f"{HOME}annonces/maison-de-l%27%C3%A9cluse/?vu=1")
    assert lead.external_id == "annonces/maison-de-l'écluse"


def test_the_newest_reference_is_opened_first():
    held = {"biens.xml": site_map(*under("annonces"))}
    maps = (f"{HOME}biens.xml",)
    result = survey(Site(held), Clues(maps=maps, shapes=("/annonces/*-#",)))
    assert names(result) == ["987", "1187", "1198", "1204"]  # the last ones are opened first
    result = survey(Site(held), Clues(maps=maps, shapes=("/annonces/*",)))
    assert names(result) == under("annonces")


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("maison-nantes", Kind.HOUSE),
        ("vente-appartements-nantes", Kind.APARTMENT),
        ("a-vendre-immeuble-nantes", Kind.BUILDING),
        ("1204-terrain-nantes", Kind.LAND),
        ("maison-avec-terrain", None),
        ("immeuble-de-trois-appartements", None),
        ("belle-maison-nantes", None),  # it could be « proche-maison-medicale »
        ("coup-de-coeur", None),
    ],
)
def test_the_kind_is_taken_only_when_it_comes_first_and_alone(name, kind):
    assert source_of("/annonces/*").read_address(f"{HOME}annonces/{name}").known.kind == kind


@pytest.mark.parametrize(
    ("name", "place"),
    [
        ("maison-la-baule-escoublac-44500-12", ("La Baule-Escoublac", "44500")),
        ("nantes-44200/appartement", ("Nantes", "44200")),
        ("maison-44600-st-nazaire-12", ("Saint-Nazaire", "44600")),
        ("maison-saint-hilaire-de-clisson-44190", ("Saint-Hilaire-de-Clisson", "44190")),
        ("appartement-lyon-69003", ("Lyon 3e Arrondissement", "69003")),
        ("appartement-paris-11eme-75011", ("Paris 11e Arrondissement", "75011")),
        ("maison-beaulieu-76260", (None, None)),  # not in Eu
        ("maison-nantes", (None, None)),  # rue de Nantes?
        ("maison-44200", (None, None)),
        ("maison-reze-44200", (None, None)),
        ("maison-nantes-44109", (None, None)),  # its INSEE code, or a reference
    ],
)
def test_a_town_is_taken_only_with_its_postcode(name, place):
    known = source_of("/annonces/*", "/annonces/*/*").read_address(f"{HOME}annonces/{name}").known
    assert (known.city, known.postcode) == place


# --- What is kept ----------------------------------------------------------------------


def with_a_list(*shown, kept=FOUR, **held):
    """A site map, and a list of what is for sale today."""
    pages = {"acheter": html(*shown), "sitemap.xml": site_map(*under("annonces", kept)), **held}
    return look(Site(pages), "/acheter Acheter")


def test_a_map_that_holds_all_that_the_list_shows_is_kept():
    """Even with homes sold years ago: a list costs all its pages each time."""
    assert with_a_list(*homes("annonces")[:2]).lists == ()


def test_a_map_that_misses_one_home_is_no_longer_kept_up():
    """And this one is the newest."""
    names = tuple(f"maison-{number}" for number in range(1204, 1236))
    clues = with_a_list(*homes("annonces", names), kept=names[:-1])
    assert clues == Clues(lists=(f"{HOME}acheter",), shapes=("/annonces/*-#",))


def test_a_list_that_has_no_end_is_not_followed():
    kept = tuple(f"maison-{number}" for number in range(500))
    shown = homes("annonces", (*kept[:9], "maison-1204"))
    assert with_a_list(*shown, kept=kept).lists == ()  # fifty pages
    assert with_a_list(*shown, kept=kept[:300]).lists == (f"{HOME}acheter",)


def test_the_longest_list_but_not_that_of_the_homes_sold():
    gone = [f"maison-{number}" for number in range(40)]
    site = Site(
        {
            "acheter": html(*homes("annonces")[:2]),
            "vente": html(*homes("annonces")),
            "achat": html(*homes("annonces", gone)),
            **{name: SOLD for name in under("annonces", gone)},
        }
    )
    clues = look(site, "/achat Achat", "/vente Ventes", "/acheter Acheter")
    assert clues.lists == (f"{HOME}vente",)


@pytest.mark.parametrize(
    "following", ['<a href="/acheter?page=2">2</a>', '<link rel="next" href="/acheter?debut=4">']
)
def test_a_list_is_as_long_as_its_pages(following):
    """« Nos exclusivités » shows five homes, and « Acheter » four on each of its pages."""
    five = homes("annonces", (*FOUR, "loft-1210"))
    acheter = html(*homes("annonces")) + "Annonces 1 à 4 sur 8" + following
    site = Site({"ventes": html(*five), "acheter": acheter})
    assert look(site, "/ventes Ventes", "/acheter Acheter").lists == (f"{HOME}acheter",)
    assert site.lists == ["ventes", "acheter"]


def test_the_list_of_the_houses_is_followed_with_the_one_of_the_flats():
    flats = [f"appartement-nantes-{number}" for number in range(1204, 1210)]
    houses = [f"maison-nantes-{number}" for number in range(1210, 1213)]
    site = Site(
        {
            "vente-appartement.asp": html(*homes("annonces", flats)),
            "vente-maison.asp": html(*homes("annonces", houses)),
            "vente-terrain.asp": html("/contact"),
        }
    )
    lists = [f"/vente-{kind}.asp Vente {kind}" for kind in ("appartement", "maison", "terrain")]
    assert look(site, *lists) == Clues(
        lists=(f"{HOME}vente-appartement.asp", f"{HOME}vente-maison.asp"),
        shapes=("/annonces/*-#",),
    )


def test_a_list_that_goes_on_without_a_link_is_not_followed():
    """Only its first page would be known, and all the rest taken for withdrawn."""
    held = {"acheter": html(*homes("annonces")) + "Annonces 1 à 4 (sur 105 trouvées)"}
    assert look(Site(held), "/acheter Acheter") is None
    held["sitemap.xml"] = site_map(*under("annonces")[:3])
    assert look(Site(held), "/acheter Acheter").maps == (f"{HOME}sitemap.xml",)


# --- The source ------------------------------------------------------------------------


def test_a_page_is_read_under_the_name_that_its_address_gives():
    source = source_of("/annonces/*-#")
    draft = source.read_page(Page(f"{HOME}annonces/maison-nantes-1204", HOUSE))
    assert (draft.external_id, draft.known.price, draft.source) == ("1204", 243_000, INFO.key)


def test_a_page_moved_to_another_one_is_gone():
    with pytest.raises(PageGoneError) as gone:
        source_of("/annonces/*-#").read_page(Page(f"{HOME}annonces/", HOUSE))
    assert str(gone.value) == GONE


def test_the_common_ways_to_number_pages_come_first():
    first = f"{HOME}acheter"
    page = Page(first, html("/acheter?page=2 2", "/annonces/maison-2 2", "/louer/2 2"))
    assert source_of("/annonces/*").next_page(page, first, 2) == f"{first}?page=2"
    page = Page(first, html("/annonces/maison-2 2", "/louer/2 2", "/acheter-20 2"))
    assert source_of("/annonces/*").next_page(page, first, 2) is None


# --- Traps -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "piece",
    [
        *("a-", "1-", "vente-", "nos ", "44000-", "maison-", "%2D", "é", "1", "/", "vendu "),
        *("maison-vendu-", "maison-vendu-1234-", "index.php/"),
    ],
)
def test_an_address_made_to_be_slow(piece):
    address = f"{HOME}annonces/{piece * 60_000}!"
    source = source_of("/annonces/*-#", "/annonces/#-*", "/annonces/*/*,#", "/vente-@-*-#")
    started = time.process_time()
    source.read_address(address)
    look(mapped(address.removeprefix(HOME)), address)
    in_time(time.process_time() - started, 6)  # half a second on a recent computer


def test_a_site_map_without_an_end_is_not_read_to_its_end(monkeypatch):
    monkeypatch.setattr(generic, "_MOST_ADDRESSES", 200)
    home = Page(HOME, "")
    visit = generic._Visit(INFO, home, Site())
    visit.maps = {"a": [f"{HOME}vente/maison-nantes-{n}" for n in range(150)]}
    visit.maps["b"] = [f"{HOME}vente/maison-reze-{n}" for n in range(150)]
    assert sum(len(family.members) for family in visit._families()) == 200


@pytest.fixture
def no_sweeping():
    """After thousands of tests, Python stops everything to sweep its memory for longer than a turn
    of the loop lasts. This is the weight of the tests, not of Scout."""
    gc.disable()
    yield
    gc.enable()


@pytest.mark.usefixtures("no_sweeping")
def test_a_site_made_to_be_slow_does_not_hold_the_loop():
    """Each link in a folder of its own: as many families as links."""
    letters = "abcdefghijklmnopqrstuvwxyz"
    links = [f"/biens-{a}{b}{c}/maison" for a in letters[:16] for b in letters for c in letters]
    home = Page(HOME, html(*links))

    async def share_of_one_turn():
        """A share, not seconds: a busy computer makes the whole reading as slow as its turns."""
        longest, began = 0, time.perf_counter()
        looking = asyncio.create_task(Generic().look(INFO, home, Site(else_=ODD)))
        while not looking.done():
            started = time.perf_counter()
            await asyncio.sleep(0.01)
            longest = max(longest, time.perf_counter() - started)
        return longest / (time.perf_counter() - began)

    # 4 % on a recent computer, and 36 at least when a step of the reading holds the loop. The
    # computer may stop for an instant, but not five times.
    assert any(asyncio.run(share_of_one_turn()) < 0.25 for _ in range(5))
