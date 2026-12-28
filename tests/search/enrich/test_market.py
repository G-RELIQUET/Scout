"""What the State is asked about the homes sold in a town, and how its lines are read."""

import asyncio
import json
from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest

from scout.core.errors import PageGoneError, SiteBrokenError, SiteChangedError
from scout.core.geo import Towns, load_towns
from scout.core.listing import Facts, Kind
from scout.core.market import Sales, market_of
from scout.core.public import Said, Service
from scout.search.enrich.market import SHEET, PastSales
from scout.search.sources.base import Page

NANTES, SAINT_HERBLAIN, REZE = "44109", "44162", "44143"
HOUSE = Facts(kind=Kind.HOUSE, price=300_000, living_area=100, city="Rezé", postcode="44400")
HEAD = (
    "id_mutation,date_mutation,valeur_fonciere,code_commune,id_parcelle,type_local,"
    "surface_reelle_bati,nombre_pieces_principales"
)
FILES = (
    "DVF 2021 (2nd semestre)",
    "DVF 2022",
    "DVF 2023",
    "DVF 2024",
    "DVF 2025",
    "DVF 2026 (1er semestre)",
)


@pytest.fixture(scope="module")
def towns() -> Towns:
    return load_towns()


@pytest.fixture(scope="module")
def villages(towns) -> list[str]:
    """Sixty of them, of 2,500 people at most."""
    codes = [f"44{n:03}" for n in range(1, 230)]
    return [code for code in codes if (town := towns.get(code)) and town.population <= 2_500][:60]


def sheet(*titles: str) -> dict:
    """That of the dataset. Each file is named after its title, to be told apart."""
    return {"resources": [{"id": one, "title": one, "type": "main"} for one in titles]}


def sold(sale="s1", price="300000", town=REZE, plot="A1", kind="Maison", area="100", rooms="4"):
    return f"{sale},2025-03-14,{price},{town},{plot},{kind},{area},{rooms}"


class Sites:
    """The two hosts: one names the files, the other reads them."""

    def __init__(self, *lines: str, files=FILES, sheet=sheet) -> None:
        self.sheet = json.dumps(sheet(*files)) if callable(sheet) else sheet
        self.lines = "\n".join([HEAD, *lines])  # in the first file, the others have none
        self.asked: list[str] = []

    def __call__(self, info) -> "Door":
        return Door(self, info.home)

    async def page(self, url: str) -> Page:
        self.asked.append(url)
        lines = self.lines if len(self.files()) == 1 else HEAD
        answer = self.sheet if url == SHEET else lines
        if isinstance(answer, Exception):
            raise answer
        return Page(url, answer)

    def files(self) -> list[str]:
        return [url for url in self.asked if url != SHEET]


class Door:
    """That of one host: it opens no address of the other."""

    def __init__(self, sites: Sites, home: str) -> None:
        self._sites = sites
        self._home = home

    async def page(self, url: str) -> Page:
        assert url.startswith(f"{self._home}/")
        return await self._sites.page(url)


def answers(sites: Sites, towns: Towns, *codes: str) -> dict[str, Said]:
    return dict(asyncio.run(PastSales().answer(codes, sites, towns)))


def homes(towns: Towns, *lines: str) -> tuple[tuple[int, int], ...]:
    """The houses sold in Rezé, with something else sold there for good measure."""
    said = answers(Sites(*lines, sold("other", kind="Appartement")), towns, REZE)[REZE]
    return Sales.from_plain(said.answer).homes[Kind.HOUSE]


def test_what_was_sold_in_the_town_of_each_home(towns):
    flat = Facts(kind=Kind.APARTMENT, price=200_000, living_area=60, city="Nantes")
    nothing = Facts(kind=Kind.LAND, price=90_000, city="Nantes")
    asked = PastSales().questions([HOUSE, nothing, flat, HOUSE], [], towns)
    assert list(asked) == [REZE, NANTES, REZE]


def test_the_towns_are_asked_together_until_they_have_too_many_sales(towns, villages):
    def together(*codes):
        return [list(some) for some in PastSales().together(codes, towns)]

    assert together() == []
    assert together(REZE, SAINT_HERBLAIN) == [[REZE, SAINT_HERBLAIN]]
    # 328,000 people in Nantes: alone, wherever it comes.
    assert together(REZE, NANTES, SAINT_HERBLAIN) == [[REZE], [NANTES], [SAINT_HERBLAIN]]
    assert together(NANTES, REZE) == [[NANTES], [REZE]]
    districts = [f"751{n:02}" for n in range(1, 21)]
    groups = together(*districts)
    assert [code for group in groups for code in group] == districts
    people = [sum(towns.get(code).population for code in group) for group in groups]
    assert all(many <= 200_000 or len(them) == 1 for many, them in zip(people, groups, strict=True))
    # All of them are in the address: not too many of the smallest.
    assert [len(group) for group in together(*villages)] == [50, 10]


def test_two_years_of_sales_from_the_files_that_hold_them(towns):
    sites = Sites(sold())
    said = answers(sites, towns, REZE, SAINT_HERBLAIN)
    assert sites.asked[0] == SHEET
    asked = [urlsplit(url) for url in sites.files()]
    assert {f"{url.scheme}://{url.netloc}" for url in asked} == {PastSales.sites[0].home}
    assert [url.path for url in asked] == [
        f"/api/resources/DVF%20{file}/data/csv/"
        for file in ("2024", "2025", "2026%20%281er%20semestre%29")
    ]
    for url in asked:
        assert {name: value for name, (value,) in parse_qs(url.query).items()} == {
            "code_commune__in": "44143,44162",
            "nature_mutation__exact": "Vente",
            "type_local__in": "Maison,Appartement,Local industriel. commercial ou assimilé",
            "date_mutation__greater": "2024-07-01",
            "columns": "id_mutation,valeur_fonciere,code_commune,id_parcelle,type_local,"
            "surface_reelle_bati,nombre_pieces_principales",
        }
    since, until = date(2024, 7, 1), date(2026, 6, 30)
    nothing = {Kind.HOUSE: (), Kind.APARTMENT: ()}
    assert said == {
        REZE: Said(
            answer=Sales(since, until, nothing | {Kind.HOUSE: ((300_000, 100),)}).to_plain(),
            dated=until,
        ),
        SAINT_HERBLAIN: Said(answer=Sales(since, until, nothing).to_plain(), dated=until),
    }


def test_what_it_gives_is_what_a_home_is_held_against(towns):
    lines = [sold(f"s{n}", price=str(200_000 + 10_000 * n)) for n in range(11)]
    said = answers(Sites(*lines), towns, REZE)[REZE]
    market = market_of(HOUSE, towns, {REZE: Sales.from_plain(said.answer)})
    assert (market.count, market.usual, market.asked) == (11, 2_500, 3_000)


def test_after_the_second_half_of_a_year(towns):
    """In spring, the files are those of five whole years."""
    sites = Sites(sold(), files=("DVF 2024", "DVF 2025", "DVF 2026"))
    said = answers(sites, towns, REZE)[REZE]
    assert Sales.from_plain(said.answer).since == date(2025, 1, 1)
    assert said.dated == date(2026, 12, 31)
    assert [urlsplit(url).path.split("%20")[1][:4] for url in sites.files()] == ["2025", "2026"]


def test_a_year_in_two_halves(towns):
    halves = ("DVF 2024", "DVF 2025 (1er semestre)", "DVF 2025 (2nd semestre)")
    sites = Sites(sold(), files=("DVF 2023", *halves, "DVF 2026 (1er semestre)"))
    said = answers(sites, towns, REZE)[REZE]
    assert Sales.from_plain(said.answer).since == date(2024, 7, 1)
    assert len(sites.files()) == 4  # not 2023


def test_neither_the_documentation_nor_the_file_that_holds_them_all(towns):
    given = sheet(*FILES, "DVF juillet 2021 - juin 2026 - fichier unique", "DVF 2025-2026")
    given["resources"] += [{"id": "x", "title": "DVF 2027", "type": "documentation"}, None, {}]
    sites = Sites(sold(), sheet=json.dumps(given))
    assert answers(sites, towns, REZE)[REZE].dated == date(2026, 6, 30)
    assert len(sites.files()) == 3


def test_a_home_sold_alone_even_on_several_lines(towns):
    """One line for each kind of land around it: the same home, the same price."""
    assert homes(towns, sold(), sold()) == ((300_000, 100),)


@pytest.mark.parametrize(
    "other",
    [
        sold(plot="A2"),
        sold(area="45"),
        sold(rooms="2"),
        sold(kind="Appartement"),
        sold(town=SAINT_HERBLAIN),
        sold(kind='"Local industriel. commercial ou assimilé"', area="60", rooms="0"),
    ],
)
def test_two_homes_for_one_price_say_nothing_of_each(towns, other):
    assert homes(towns, sold(), other) == ()


@pytest.mark.parametrize(
    "line",
    [
        sold(kind='"Local industriel. commercial ou assimilé"'),
        sold(price="1"),
        sold(price="999"),
        sold(price=""),
        sold(area=""),
        sold(area="0"),
        sold(area="8"),
        sold(town=NANTES),  # that nobody asked about
    ],
)
def test_what_is_not_the_price_of_a_home(towns, line):
    assert homes(towns, line) == ()


def test_prices_and_areas_are_whole(towns):
    assert homes(towns, sold(price="279500.0", area="112.0")) == ((279_500, 112),)
    assert homes(towns, sold(price="1000", area="9")) == ((1_000, 9),)


def test_nothing_sold_in_a_village_is_an_answer(towns, villages):
    said = answers(Sites(), towns, villages[0])[villages[0]]
    assert Sales.from_plain(said.answer).homes == {Kind.HOUSE: (), Kind.APARTMENT: ()}


def test_nothing_sold_where_many_people_live_is_a_changed_service(towns):
    """A code or a kind that is not written as before finds nothing, and says nothing."""
    with pytest.raises(SiteChangedError, match="mettez Scout à jour"):
        answers(Sites(), towns, REZE)


@pytest.mark.parametrize(
    "files",
    [
        (),
        ("Ventes 2025", "Ventes 2026"),
        ("DVF 2025", "DVF 2026 (1er semestre)"),  # half a year is missing
        ("DVF 2023", "DVF 2024", "DVF 2026 (1er semestre)"),
        ("DVF 2024", "DVF 2025", "DVF 2025", "DVF 2026 (1er semestre)"),
    ],
)
def test_files_with_a_hole_or_another_name_are_a_changed_service(towns, files):
    sites = Sites(sold(), files=files)
    with pytest.raises(SiteChangedError, match="mettez Scout à jour"):
        answers(sites, towns, REZE)
    assert sites.files() == []


@pytest.mark.parametrize(
    "answer", ["[]", "null", "{}", '{"resources": null}', '{"resources": [1]}']
)
def test_a_sheet_of_another_shape_is_a_changed_service(towns, answer):
    with pytest.raises(SiteChangedError, match="mettez Scout à jour"):
        answers(Sites(sheet=answer), towns, REZE)


@pytest.mark.parametrize(
    "lines",
    [
        "",
        '{"data": []}',
        HEAD.replace("id_parcelle", "parcelle"),
        "\n".join([HEAD, sold(price="cher")]),
        "\n".join([HEAD, sold(area="1e999")]),
        "\n".join([HEAD, "s1,2025-03-14,300000"]),
    ],
)
def test_lines_of_another_shape_are_a_changed_service(towns, villages, lines):
    """Even where nothing sold would be an answer."""
    sites = Sites()
    sites.lines = lines
    with pytest.raises(SiteChangedError, match="mettez Scout à jour"):
        answers(sites, towns, villages[0])


@pytest.mark.parametrize("gone", ["sheet", "lines"])
def test_a_page_for_people_or_a_file_that_is_not_ready_is_a_closed_service(towns, gone):
    sites = Sites(sold())
    setattr(sites, gone, PageGoneError("Ailleurs."))
    with pytest.raises(SiteBrokenError, match="fermé pour le moment"):
        answers(sites, towns, REZE)


def test_its_first_site_bears_the_name_of_the_service():
    """That is where the user turns it off."""
    assert PastSales.service is Service.SALES
    assert [site.key for site in PastSales.sites] == [Service.SALES, "sales-files"]
    assert not any(site.kinds for site in PastSales.sites)
    assert SHEET.startswith(PastSales.sites[1].home + "/")
