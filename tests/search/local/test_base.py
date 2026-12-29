"""The contract of the local agencies: an invented site, and the source made of it by a reader."""

import asyncio
import re
from time import process_time

import pytest

from scout.core.agency import Clues
from scout.core.errors import DailyLimitError, PageGoneError, SiteChangedError
from scout.core.geo import load_towns
from scout.core.listing import Channel, Fact, Kind, ListingDraft, Origin
from scout.core.scope import Scope, Zone
from scout.core.state import SourceInfo
from scout.search.local.base import AgencySource, links, named_links, next_page
from scout.search.sources.base import Page, Target
from tests.patience import in_time

HOME = "https://www.agence.example"
INFO = SourceInfo(key="agence.example", label="Agence", home=HOME, kinds=frozenset(Kind))
HOUSES_IN_NANTES = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44109"})),))


class Agency(AgencySource):
    """Its addresses: /maison/12, or /maison/nantes-44000/12."""

    def read_address(self, url):
        found = re.fullmatch(rf"{HOME}/(maison|terrain)/(?:([a-z]+)-(\d+)/)?(\d+)", url)
        if found is None:
            return None
        kind = {"maison": Kind.HOUSE, "terrain": Kind.LAND}[found[1]]
        said = {"kind": kind, "city": found[2], "postcode": found[3]}
        facts = tuple(Fact(k, v, Origin.ADDRESS) for k, v in said.items() if v)
        return ListingDraft(
            source=self.info.key, external_id=found[4], channel=Channel.SITE, url=url, facts=facts
        )


class Site:
    """Stands for the door: what it has at each address, and what it was asked for."""

    def __init__(self, *, half=150, **held):
        self.held = {f"{HOME}/{name}": text for name, text in held.items()}
        self.half = half  # of the daily limit, for lists
        self.asked = []

    async def file(self, url):
        self.asked.append(url)
        return self.held[url].encode()

    async def results(self, url):
        self.asked.append(url)
        if url not in self.held:
            raise PageGoneError("Plus en ligne.")
        return Page(url, self.held[url])

    def results_left(self):
        return max(self.half - len(self.asked), 0)


def site_map(*names):
    entries = "".join(f"<url><loc>{HOME}/{name}</loc></url>" for name in names)
    return f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'


def html(*addresses):
    return "".join(f'<a href="{address}">Voir le bien</a>' for address in addresses)


def survey(site, clues, *, local=True):
    target = Target(HOUSES_IN_NANTES, load_towns(), local=local)
    return asyncio.run(Agency(INFO, clues).discover(target, site))


def names(result):
    return [lead.external_id for lead in result.leads]


MAPS = Clues(maps=(f"{HOME}/biens.xml",))
LISTS = Clues(lists=(f"{HOME}/vente",))


def test_a_home_that_names_no_town_is_worth_a_look_on_the_site_of_an_agency():
    held = site_map("maison/1", "maison/nantes-44000/2", "maison/lyon-69001/3", "terrain/4", "blog")
    result = survey(Site(**{"biens.xml": held}), MAPS)
    assert names(result) == ["1", "2"]
    assert (result.listed, result.unplaced) == (4, 0)
    # On the site of a network, it would be anywhere in the country.
    assert names(survey(Site(**{"biens.xml": held}), MAPS, local=False)) == ["2"]


def test_a_map_that_says_http_is_read_as_https():
    held = site_map("maison/1").replace(HOME, HOME.replace("https", "http"))
    (lead,) = survey(Site(**{"biens.xml": held}), MAPS).leads
    assert lead.url == f"{HOME}/maison/1"


def test_a_list_is_followed_to_its_last_page():
    site = Site(
        **{
            "vente": html("/maison/1", "/maison/2", "/vente?page=2", "/vente?page=3"),
            "vente?page=2": html("/maison/2", "maison/3", "/vente?page=3", "/vente"),
            "vente?page=3": html("/maison/4", "/vente", "/vente?page=2"),
        }
    )
    result = survey(site, LISTS)
    assert names(result) == ["4", "3", "2", "1"]
    assert result.listed == 4
    assert len(site.asked) == 3


def test_the_latest_home_comes_last_whatever_the_order_of_the_list(monkeypatch):
    """It is the first one that Scout opens."""
    site = Site(vente=html("/maison/12", "/maison/340", "/maison/7"))
    assert names(survey(site, LISTS)) == ["7", "340", "12"]  # it shows « 12 » first
    monkeypatch.setattr(Agency, "numbered", True)
    assert names(survey(site, LISTS)) == ["7", "12", "340"]


@pytest.mark.parametrize("words", ["{}", "Page {}"])
@pytest.mark.parametrize("count", [2, 3])
def test_a_list_that_counts_from_0_is_read_whole(count, words):
    """« 2 » leads to « ?page=1 ». Nothing would say that the homes of that page are missing."""

    def page(at):
        others = [(n, words.format(n + 1)) for n in range(count) if n != at]
        others += [(at + 1, "Suivant")] if at + 1 < count else []
        pager = "".join(f'<a href="/vente?page={n}">{said}</a>' for n, said in others)
        return html(f"/maison/{at + 1}") + pager

    site = Site(vente=page(0), **{f"vente?page={n}": page(n) for n in range(1, count)})
    assert names(survey(site, LISTS)) == ["3", "2", "1"][-count:]
    assert len(site.asked) == count


def test_a_list_that_counts_from_0_may_have_no_end_either():
    pages = {f"vente?page={n}": f'<a href="/vente?page={n + 1}">{n + 2}</a>' for n in range(1, 60)}
    site = Site(vente=html("/maison/1") + '<a href="/vente?page=1">2</a>', **pages)
    with pytest.raises(SiteChangedError):
        survey(site, LISTS)


def test_a_list_that_goes_round_in_circles_ends():
    held = '<link rel="next" href="/vente">' + html("/maison/1")
    site = Site(vente=held)
    assert names(survey(site, LISTS)) == ["1"]
    assert len(site.asked) == 1


def test_a_list_that_goes_round_before_its_end_is_not_believed():
    held = '<link rel="next" href="/vente">' + html("/maison/1") + "Page 1 sur 3"
    with pytest.raises(SiteChangedError):
        survey(Site(vente=held), LISTS)


def test_a_list_without_an_end_is_not_believed():
    pages = {f"vente?page={n}": html("/maison/1", f"/vente?page={n + 1}") for n in range(2, 60)}
    site = Site(vente=html("/maison/1", "/vente?page=2"), **pages)
    with pytest.raises(SiteChangedError):
        survey(site, LISTS)


def drawn(way, last=3):
    """Its links are made in the browser, by a program that is told how many there are."""
    options = f"startPage: 1, totalPages: {last}, visiblePages: 3, href: '{way}', first: 'Début'"
    return f"<ul id=pages></ul><script>$('#pages').twbsPagination({{ {options} }});</script>"


def test_a_list_whose_pages_are_drawn_by_a_program_is_read_whole():
    """Scout runs no program, and the address is written there all the same."""
    pages = drawn("?Page={{number}}&tri=")
    site = Site(
        **{
            "vente": html("/maison/1") + "Page 1 sur 3" + pages,
            "vente?Page=2&tri=": html("/maison/2") + "Page 2 sur 3" + pages,
            "vente?Page=3&tri=": html("/maison/3") + "Page 3 sur 3" + pages,
        }
    )
    assert names(survey(site, LISTS)) == ["3", "2", "1"]


@pytest.mark.parametrize(
    "way", ["#page={{number}}", "javascript:void(0)", "https://ailleurs.example/?page={{page}}"]
)
def test_a_drawn_link_that_leads_nowhere_is_not_followed(way):
    assert next_page(Page(f"{HOME}/vente", drawn(way)), f"{HOME}/vente", 2) is None


def test_a_single_drawn_page_is_the_last_one():
    page = Page(f"{HOME}/vente", drawn("?page={{page}}", last=1))
    assert next_page(page, f"{HOME}/vente", 2) is None


@pytest.mark.parametrize(
    "said",
    [
        "Annonces 1 à 12 (sur 105 trouvées)",
        "<p>Affichage de <b>1</b> à <b>12</b> sur <b>105</b> biens</p>",
        "Page 1 sur 9",
    ],
)
def test_a_list_that_says_it_goes_on_is_not_taken_for_whole(said):
    """All that its other pages show would be taken for withdrawn."""
    with pytest.raises(SiteChangedError):
        survey(Site(vente=html("/maison/1") + said), LISTS)


@pytest.mark.parametrize(
    "said",
    [
        "Annonces 1 à 12 (sur 12 trouvées)",
        "Page 1 sur 1",
        "<p>Avis 1 à 5 sur 230</p>",
        "Ouvert de 9 à 12 sur 24 heures",
    ],
)
def test_a_list_shown_to_its_end_is_whole(said):
    assert names(survey(Site(vente=html("/maison/1") + said), LISTS)) == ["1"]


def test_half_of_the_day_is_kept_for_the_homes():
    """A survey cut in its middle would be of no use: it goes to its end, or is not begun."""
    site = Site(
        half=1, vente=html("/maison/1", "/vente?page=2"), **{"vente?page=2": html("/maison/2")}
    )
    assert names(survey(site, LISTS)) == ["2", "1"]
    with pytest.raises(DailyLimitError):
        survey(site, LISTS)
    assert len(site.asked) == 2
    # A site map is no page.
    assert names(survey(Site(half=0, **{"biens.xml": site_map("maison/1")}), MAPS)) == ["1"]


def test_nothing_missing_goes_unnoticed():
    """Whoever leaves a survey would be taken for withdrawn."""
    with pytest.raises(SiteChangedError):
        survey(Site(vente=html("/contact")), LISTS)
    with pytest.raises(PageGoneError):
        survey(Site(vente=html("/maison/1", "/vente?page=2")), LISTS)


@pytest.mark.parametrize(
    ("first", "following"),
    [
        ("/vente", "/vente?page=2"),
        ("/vente/", "/vente/page/2/"),
        ("/vente", "/vente/page-2"),
        ("/vente", "/vente/2"),
        ("/vente.html", "/vente-p2.html"),
        ("/biens?type=maison", "/biens?type=maison&p=2"),
        ("/biens?type=maison", "/biens?paged=2&type=maison"),
        ("/vente/44", "/vente/44/2"),
    ],
)
def test_the_next_page_is_known_by_its_address(first, following):
    page = Page(f"{HOME}{first}", html("/maison/2", "/vente/9", following, "/blog/page/2"))
    assert next_page(page, f"{HOME}{first}", 2) == f"{HOME}{following}"
    assert next_page(page, f"{HOME}{first}", 3) is None


def test_a_figure_among_the_links_does_not_change_the_way_to_count():
    """« À 3 » leads to page 2: these are three rooms, and the other links say what they mean."""
    held = html("/vente?page=2") + "".join(
        f'<a href="/vente?{query}">{words}</a>'
        for query, words in (("page=2", "À 3"), ("page=2", "2"), ("page=3", "3"), ("page=9", "9"))
    )
    assert next_page(Page(f"{HOME}/vente", held), f"{HOME}/vente", 2) == f"{HOME}/vente?page=2"


def test_the_next_page_is_the_one_of_this_list():
    page = Page(f"{HOME}/vente", html("/location?page=2", "/vente?page=2&type=terrain"))
    assert next_page(page, f"{HOME}/vente", 2) is None
    elsewhere = Page(f"{HOME}/vente", '<a rel="next" href="https://ailleurs.example/2">')
    assert next_page(elsewhere, f"{HOME}/vente", 2) is None


def test_the_links_of_a_page_stay_on_its_site():
    held = (
        '<base href="/biens/"><a href="maison-1">Maison <b>à Nantes</b></a>'
        '<a href="http://agence.example/2#photos"></a><a href="https://ailleurs.example/3">3</a>'
        '<a href="http://[">4</a><a href="tel:0102030405">5</a><a href="maison-1">encore</a>'
    )
    page = Page(f"{HOME}/vente", held)
    assert links(page) == [f"{HOME}/biens/maison-1", "https://agence.example/2"]
    assert named_links(page)[0] == (f"{HOME}/biens/maison-1", "Maison à Nantes")


@pytest.mark.parametrize("link", ["<a href=/{}>y ", "<a href=/{}>", "<a href=/{}>y</a> "])
def test_a_page_of_links_without_an_end_is_soon_read(link):
    """When nobody closes them, each link holds the words of all the next ones."""
    page = Page(f"{HOME}/vente", "".join(link.format(n) for n in range(40_000)))
    started = process_time()
    found = named_links(page)
    in_time(process_time() - started, 10)  # a second on a recent computer, and hours before
    assert found[0][0] == f"{HOME}/0" and len(found) == 5_000
