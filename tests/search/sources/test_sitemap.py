import asyncio
import gzip
import re
import threading
import time
import tracemalloc
from dataclasses import replace
from itertools import islice

import pytest

from scout.core.errors import SiteChangedError, SiteUnreachableError
from scout.core.geo import Town, Towns
from scout.core.listing import Channel, Fact, Kind, ListingDraft, Origin
from scout.core.scope import Scope, Zone
from scout.core.state import SourceInfo
from scout.search.sources import sitemap
from scout.search.sources.base import Target
from scout.search.sources.sitemap import SitemapSource, distinct, read_sitemap
from scout.search.sources.text import facts
from tests.patience import in_time

HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n'
SITE = "https://www.agence.example"


def urlset(*addresses: str) -> bytes:
    entries = "".join(f"<url><loc>{address}</loc></url>" for address in addresses)
    return f"{HEAD}<urlset>{entries}</urlset>".encode()


def index(*addresses: str) -> bytes:
    entries = "".join(f"<sitemap><loc>{address}</loc></sitemap>" for address in addresses)
    return f"{HEAD}<sitemapindex>{entries}</sitemapindex>".encode()


def addresses(body: bytes) -> list[str]:
    return list(read_sitemap(body).addresses)


# --- One file -------------------------------------------------------------------


def test_a_site_map_gives_its_addresses_in_order():
    body = f"""{HEAD}
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url><loc>{SITE}/b</loc><lastmod>2026-04-21</lastmod><priority>0.8</priority></url>
          <url><loc>{SITE}/d</loc></url>
          <url><lastmod>2026-09-16T02:30:00+02:00</lastmod><loc>{SITE}/a</loc></url>
          <url><loc>{SITE}/c</loc><lastmod>hier</lastmod></url>
        </urlset>""".encode()
    read = read_sitemap(body)
    assert not read.is_index
    assert read.addresses == (f"{SITE}/b", f"{SITE}/d", f"{SITE}/a", f"{SITE}/c")


def test_an_index_gives_its_files():
    read = read_sitemap(index(f"{SITE}/maisons.xml", f"{SITE}/terrains.xml"))
    assert read.is_index
    assert read.addresses == (f"{SITE}/maisons.xml", f"{SITE}/terrains.xml")


def test_addresses_come_out_as_a_browser_would_use_them():
    body = urlset(
        f"\n  {SITE}/?a=1&amp;b=2\n", f"<![CDATA[{SITE}/l'été]]>", f"{SITE}/&#233;t&#xe9;"
    )
    assert addresses(body) == [f"{SITE}/?a=1&b=2", f"{SITE}/l'été", f"{SITE}/été"]


def test_only_web_addresses_are_kept():
    body = urlset("http://agence.example/a", "ftp://agence.example/b", "/c", "", f"{SITE}/d")
    assert addresses(body) == ["http://agence.example/a", f"{SITE}/d"]


def test_an_address_longer_than_the_rule_is_not_kept():
    longest = f"{SITE}/{'a' * (2_047 - len(SITE))}"
    assert addresses(urlset(longest, f"{longest}a", f"{SITE}/d")) == [longest, f"{SITE}/d"]


def test_other_languages_and_pictures_are_not_entries():
    body = f"""{HEAD}
        <urlset xmlns:xhtml="http://www.w3.org/1999/xhtml" xmlns:image="urn:image">
          <url>
            <loc>{SITE}/a</loc>
            <xhtml:link rel="alternate" hreflang="en" href="{SITE}/en/a"/>
            <image:image><image:loc>{SITE}/a.jpg</image:loc></image:image>
            <video><loc>{SITE}/a.mp4</loc></video>
          </url>
        </urlset>""".encode()
    assert addresses(body) == [f"{SITE}/a"]


def test_tags_may_have_a_prefix():
    body = f'<s:urlset xmlns:s="urn:s"><s:url><s:loc>{SITE}/a</s:loc></s:url></s:urlset>'
    assert addresses(body.encode()) == [f"{SITE}/a"]


@pytest.mark.parametrize("before", ["\n", " \r\n\t ", " " * 1_500_000])
def test_an_empty_line_before_the_first_tag_does_no_harm(before):
    assert addresses(before.encode() + urlset(f"{SITE}/1")) == [f"{SITE}/1"]


def test_a_file_that_holds_nothing_but_spaces_is_refused():
    with pytest.raises(SiteChangedError):
        read_sitemap(b" \n" * 700_000)


def test_the_title_of_the_first_picture_stays_with_its_address():
    picture = "<image:image><image:title>{}</image:title></image:image>"
    first, second = picture.format(" Maison à\n vendre &amp; belle "), picture.format("Autre")
    body = (
        f"<urlset xmlns:image='x'><url>{first}{second}<loc>{SITE}/1</loc></url>"
        f"<url><loc>{SITE}/2</loc><title>Rien</title></url>"
        f"<url><loc>{SITE}/3</loc>{picture.format('a' * 3_000)}</url></urlset>"
    )
    found = read_sitemap(body.encode())
    assert found.addresses == (f"{SITE}/1", f"{SITE}/2", f"{SITE}/3")
    assert found.titles == {f"{SITE}/1": "Maison à vendre & belle"}


def test_another_encoding_is_read():
    body = urlset(f"{SITE}/été").decode().replace("UTF-8", "ISO-8859-1")
    assert addresses(body.encode("latin-1")) == [f"{SITE}/été"]


# --- Zipped files ---------------------------------------------------------------


def test_a_zipped_file_is_recognised_by_its_content():
    assert addresses(gzip.compress(urlset(f"{SITE}/a"))) == [f"{SITE}/a"]


def test_a_file_zipped_in_several_pieces_is_read_whole():
    body = urlset(f"{SITE}/a", f"{SITE}/b")
    assert addresses(gzip.compress(body[:80]) + gzip.compress(body[80:])) == addresses(body)


@pytest.mark.parametrize("missing", [1, 8, 40])
def test_a_zipped_file_cut_short_is_refused(missing):
    with pytest.raises(SiteChangedError):
        read_sitemap(gzip.compress(urlset(f"{SITE}/a"))[:-missing])


def test_a_zipped_file_damaged_anywhere_is_refused():
    zipped = gzip.compress(urlset(*(f"{SITE}/{n}" for n in range(20))))
    for place in range(10, len(zipped)):  # after the header, which holds a date
        damaged = bytearray(zipped)
        damaged[place] ^= 0xFF
        with pytest.raises(SiteChangedError):
            read_sitemap(bytes(damaged))


# --- Complete or nothing --------------------------------------------------------


def test_a_file_cut_anywhere_is_refused():
    body = urlset(f"{SITE}/a", f"{SITE}/b")
    for end in range(len(body)):
        with pytest.raises(SiteChangedError):
            read_sitemap(body[:end])


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"Service momentan\xc3\xa9ment indisponible",
        b"<!DOCTYPE html><html><body><p>Erreur</p></body></html>",
        f"<html><body><a href='{SITE}/a'>Maison</a></body></html>".encode(),
        f"<rss><item><loc>{SITE}/a</loc></item></rss>".encode(),
        urlset(),
        index(),
        urlset("/a", "ftp://agence.example/b"),
    ],
)
def test_a_file_without_addresses_or_of_another_kind_is_refused(body):
    with pytest.raises(SiteChangedError) as caught:
        read_sitemap(body)
    assert "illisible" in str(caught.value)
    assert caught.value.__cause__ is not None  # the detail, for the log


# --- Hostile files --------------------------------------------------------------


def test_an_xml_that_defines_its_own_entities_is_refused():
    body = f"""<!DOCTYPE urlset [<!ENTITY site "{SITE}">]>
        <urlset><url><loc>&site;/a</loc></url></urlset>"""
    with pytest.raises(SiteChangedError):
        read_sitemap(body.encode())


def test_a_billion_laughs_are_refused_at_once():
    laughs = "".join(
        f'<!ENTITY lol{n} "{f"&lol{n - 1};" * 10}">' for n in range(1, 10)
    )  # a billion times « lol », once unfolded
    body = f"""<?xml version="1.0"?>
        <!DOCTYPE urlset [<!ENTITY lol0 "lol">{laughs}]>
        <urlset><url><loc>{SITE}/&lol9;</loc></url></urlset>"""
    start = time.process_time()
    with pytest.raises(SiteChangedError):
        read_sitemap(body.encode())
    in_time(time.process_time() - start, 1)


def test_a_small_zip_that_becomes_huge_is_stopped():
    megabyte = gzip.compress(b" " * 1_000_000)
    bomb = gzip.compress(b"<urlset>") + megabyte * 1_000
    with pytest.raises(SiteChangedError) as caught:
        read_sitemap(bomb)
    assert "200 MB" in str(caught.value.__cause__)


@pytest.mark.parametrize("piece", [b"<url>", b"\n"])
def test_a_file_written_to_fill_the_memory_does_not(piece):
    body = b"<urlset>" + piece * 2_000_000
    tracemalloc.start()
    with pytest.raises(SiteChangedError):
        read_sitemap(body)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 3 * len(body)


def test_an_ordinary_large_file_is_read_quickly_in_little_memory():
    entry = "".join(
        f'<xhtml:link rel="alternate" hreflang="l{n}" href="{SITE}/l{n}/maison-inventee"/>\n'
        for n in range(8)
    )
    entries = (f"<url><loc>{SITE}/maison-inventee/{n}</loc>{entry}</url>" for n in range(40_000))
    body = f"<urlset>{''.join(entries)}</urlset>".encode()
    assert len(body) > 30_000_000
    start = time.process_time()
    assert len(read_sitemap(body).addresses) == 40_000
    in_time(time.process_time() - start, 10)  # half a second on an ordinary computer
    tenth = body[: len(body) // 10].rpartition(b"<url>")[0] + b"</urlset>"
    tracemalloc.start()  # ten times slower
    read_sitemap(tenth)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 2 * len(tenth)


# --- A whole survey -------------------------------------------------------------

NANTES = Town("44109", "Nantes", ("44000",), 47.23, -1.55)
REZE = Town("44143", "Rezé", ("44400",), 47.18, -1.55)
HOUSES_IN_NANTES = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44109"})),))
ADDRESS = re.compile(
    r"https?://[^/]+/vente/(house|land)/(?:([a-z-]+)-)?([0-9]{5})/([0-9]+(?:-[0-9]+)?)"
)


class Example(SitemapSource):
    """A site that gives the name and the postcode of a town, or its INSEE code alone."""

    info = SourceInfo(
        key="exemple", label="Exemple", home=SITE, kinds=frozenset({Kind.HOUSE, Kind.LAND})
    )
    lists = (f"{SITE}/annonces.xml",)

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(url)
        if found is None:
            return None
        kind, city, code, number = found.groups()
        place = {"city": city, "postcode": code} if city else {"insee": code}
        return ListingDraft(
            source="exemple",
            external_id=number,
            channel=Channel.SITE,
            url=url,
            facts=facts(Origin.ADDRESS, kind=kind, **place),
        )


class Files:
    """The door of a site that has these files only."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = {f"{SITE}/{name}": body for name, body in files.items()}
        self.asked: list[str] = []

    async def file(self, url: str) -> bytes:
        self.asked.append(url)
        if url not in self.files:
            raise SiteUnreachableError("Ce site ne répond pas.")
        return self.files[url]


def survey(source: SitemapSource, files: dict[str, bytes], towns: Towns | None = None):
    target = Target(HOUSES_IN_NANTES, towns or Towns([NANTES, REZE]))
    return asyncio.run(source.discover(target, Files(files)))


def ids(found) -> list[str]:
    return [lead.external_id for lead in found.leads]


def test_a_survey_keeps_what_the_target_wants_and_counts_the_rest():
    found = survey(
        Example(),
        {
            "annonces.xml": urlset(
                f"{SITE}/vente/house/nantes-44000/1",
                f"{SITE}/vente/house/reze-44400/2",
                f"{SITE}/vente/land/nantes-44000/3",
                f"{SITE}/vente/house/bruxelles-99999/4",
                f"{SITE}/vente/house/nantes-44000/5",
                f"{SITE}/ville/nantes-44000",
            )
        },
    )
    assert ids(found) == ["1", "5"]
    assert (found.listed, found.unplaced) == (5, 1)


def test_the_same_listing_counts_once_in_one_file_or_in_two():
    source = Example()
    source.lists = (f"{SITE}/a.xml", f"{SITE}/b.xml")
    house = f"{SITE}/vente/house/nantes-44000"
    files = {
        "a.xml": urlset(f"{house}/1", f"{house}/2", f"{house}/1"),
        "b.xml": urlset(f"{house}/2"),
    }
    found = survey(source, files)
    assert (ids(found), found.listed) == (["1", "2"], 2)


def test_a_source_may_read_the_title_beside_an_address():
    class Titled(Example):
        def read_entry(self, url: str, title: str) -> ListingDraft | None:
            lead = self.read_address(url)
            return lead and replace(lead, title=title)

    entry = f"<loc>{SITE}/vente/house/nantes-44000/1</loc>"
    picture = "<image:image><image:title>Longère</image:title></image:image>"
    body = f"<urlset xmlns:image='x'><url>{entry}{picture}</url></urlset>"
    (lead,) = survey(Titled(), {"annonces.xml": body.encode()}).leads
    assert lead.title == "Longère"


def test_a_file_without_a_listing_is_ordinary_on_a_site_that_mixes_everything():
    source = Example()
    source.lists, source.mixed = (f"{SITE}/a.xml", f"{SITE}/b.xml"), True
    files = {
        "a.xml": urlset(f"{SITE}/bureaux/1"),
        "b.xml": urlset(f"{SITE}/vente/house/nantes-44000/2"),
    }
    assert ids(survey(source, files)) == ["2"]
    with pytest.raises(SiteChangedError):
        survey(source, files | {"b.xml": urlset(f"{SITE}/bureaux/2")})


def test_the_most_recent_comes_last_when_the_references_tell_it():
    source = Example()
    source.lists = (f"{SITE}/a.xml", f"{SITE}/b.xml")
    house, more = f"{SITE}/vente/house/nantes-44000", "9" * 1900
    files = {
        "a.xml": urlset(f"{house}/100", f"{house}/9", f"{house}/{more}"),
        "b.xml": urlset(f"{house}/20-3"),
    }
    assert ids(survey(source, files)) == ["100", "9", more, "20-3"]
    source.numbered = True
    assert ids(survey(source, files)) == ["9", "20-3", "100", more]


def test_an_address_on_another_site_is_not_a_listing_of_this_one():
    path = "vente/house/nantes-44000"
    found = survey(
        Example(),
        {
            "annonces.xml": urlset(
                f"https://www.agence.example/{path}/1",
                f"https://agence.example/{path}/2",
                f"http://www.agence.example/{path}/3",
                f"https://www.autre.example/{path}/4",
                f"https://www.agence.example.autre.example/{path}/5",
                f"https://autre.agence.example/{path}/6",
            )
        },
    )
    assert (ids(found), found.listed) == (["1", "2", "3"], 3)


def test_an_index_leads_to_the_files_that_the_source_follows():
    class OnlySales(Example):
        def follows(self, url: str) -> bool:
            return "ventes" in url

    files = {
        "annonces.xml": index(
            f"{SITE}/ventes-1.xml",
            f"{SITE}/locations.xml",
            f"{SITE}/ventes-2.xml.gz",
        ),
        "ventes-1.xml": urlset(f"{SITE}/vente/house/nantes-44000/1"),
        "ventes-2.xml.gz": gzip.compress(urlset(f"{SITE}/vente/house/nantes-44000/2")),
    }
    door = Files(files)
    target = Target(HOUSES_IN_NANTES, Towns([NANTES]))
    found = asyncio.run(OnlySales().discover(target, door))
    assert ids(found) == ["1", "2"]
    assert door.asked == [f"{SITE}/{name}" for name in files]


def test_a_file_is_read_once_however_often_it_is_listed():
    source = Example()
    source.lists = (f"{SITE}/a.xml", f"{SITE}/index.xml", f"{SITE}/a.xml")
    files = {
        "a.xml": urlset(f"{SITE}/vente/house/nantes-44000/1"),
        "index.xml": index(f"{SITE}/a.xml", f"{SITE}/b.xml", f"{SITE}/b.xml", f"{SITE}/index.xml"),
        "b.xml": urlset(f"{SITE}/vente/house/nantes-44000/2"),
    }
    door = Files(files)
    asyncio.run(source.discover(Target(HOUSES_IN_NANTES, Towns([NANTES])), door))
    assert door.asked == [f"{SITE}/{name}" for name in files]


@pytest.mark.parametrize("problem", [None, b"<urlset><url>", urlset(f"{SITE}/vente/maison-1")])
def test_one_file_missing_faulty_or_with_no_known_address_fails_the_whole_survey(problem):
    source = Example()
    source.lists = (f"{SITE}/a.xml", f"{SITE}/b.xml")
    files = {"a.xml": urlset(f"{SITE}/vente/house/nantes-44000/1"), "b.xml": problem}
    if problem is None:
        del files["b.xml"]
    with pytest.raises(SiteUnreachableError if problem is None else SiteChangedError):
        survey(source, files)


@pytest.mark.parametrize(
    ("most", "files"),
    [
        ({"_MOST": 2}, {"annonces.xml": 3}),  # one file
        ({"_MOST": 2}, {"a.xml": 2, "b.xml": 1}),  # all of them
        ({"_MOST_FILES": 2}, {"a.xml": 1, "b.xml": 1}),  # with the index, three
    ],
)
def test_a_list_without_an_end_is_refused(most, files, monkeypatch):
    houses = iter(f"{SITE}/vente/house/nantes-44000/{number}" for number in range(9))
    bodies = {name: urlset(*islice(houses, held)) for name, held in files.items()}
    if "annonces.xml" not in bodies:
        bodies["annonces.xml"] = index(*(f"{SITE}/{name}" for name in files))
    assert survey(Example(), bodies).listed == 3 if "_MOST" in most else 2
    for name, limit in most.items():
        monkeypatch.setattr(sitemap, name, limit)
    with pytest.raises(SiteChangedError):
        survey(Example(), bodies)


def test_an_index_inside_an_index_is_refused():
    files = {
        "annonces.xml": index(f"{SITE}/ventes.xml"),
        "ventes.xml": index(f"{SITE}/ventes-1.xml"),
        "ventes-1.xml": urlset(f"{SITE}/vente/house/nantes-44000/1"),
    }
    with pytest.raises(SiteChangedError):
        survey(Example(), files)


def test_an_index_without_any_file_to_follow_is_refused():
    class Sales(Example):
        lists = (f"{SITE}/annonces.xml", f"{SITE}/index.xml")

        def follows(self, url: str) -> bool:
            return "ventes" in url

    files = {
        "annonces.xml": urlset(f"{SITE}/vente/house/nantes-44000/1"),
        "index.xml": index(f"{SITE}/locations.xml"),
    }
    with pytest.raises(SiteChangedError):
        survey(Sales(), files)


def test_the_loop_goes_on_beating_while_a_survey_is_read(monkeypatch):
    here = threading.get_ident()
    threads: set[int] = set()

    def read(body: bytes):
        threads.add(threading.get_ident())
        return read_sitemap(body)

    class Watched(Example):
        def read_address(self, url: str) -> ListingDraft | None:
            threads.add(threading.get_ident())
            return super().read_address(url)

    monkeypatch.setattr(sitemap, "read_sitemap", read)
    survey(Watched(), {"annonces.xml": urlset(f"{SITE}/vente/house/nantes-44000/1")})
    assert threads
    assert here not in threads


def test_a_town_is_looked_for_once_however_many_listings_it_has():
    class Counted(Towns):
        asked = 0

        def named(self, name, code=None):
            self.asked += 1
            return super().named(name, code)

    towns = Counted([NANTES, REZE])
    house = f"{SITE}/vente/house/nantes-44000"
    body = urlset(*(f"{house}/{number}" for number in range(200)))
    assert survey(Example(), {"annonces.xml": body}, towns).listed == 200
    assert towns.asked <= 2


def test_listings_are_told_apart_by_each_part_of_their_place():
    neighbour = Town("44999", "Voisine", ("44000",), 47.2, -1.5)
    namesake = Town("38999", "Nantes", ("38000",), 45.2, 5.7)
    places = ("nantes-44000/1", "voisine-44000/2", "nantes-38000/3", "44109/4", "44999/5")
    body = urlset(*(f"{SITE}/vente/house/{place}" for place in places))
    found = survey(Example(), {"annonces.xml": body}, Towns([NANTES, neighbour, namesake]))
    assert (ids(found), found.listed) == (["1", "4"], 5)


def test_only_the_kind_and_the_place_make_a_listing_wanted():
    """``discover`` gives the same answer to every house of a town without asking again."""
    target = Target(HOUSES_IN_NANTES, Towns([NANTES, REZE]))
    lead = Example().read_address(f"{SITE}/vente/house/nantes-44000/1")
    other = Example().read_address(f"{SITE}/vente/house/reze-44400/2")
    more = {"price": 2_000_000, "rooms": 1, "living_area": 9, "transaction": "rent", "floor": 3}
    for name, value in more.items():
        fact = Fact(name, value, Origin.ADDRESS)
        for draft, wanted in ((lead, True), (other, False)):
            richer = ListingDraft(
                source="exemple",
                external_id="1",
                channel=Channel.SITE,
                facts=(*draft.facts, fact),
            )
            assert target.wants(richer) is wanted


def test_distinct_listings_come_in_the_order_of_the_file():
    house = f"{SITE}/vente/house/nantes-44000"
    addresses = [f"{house}/{n}" for n in (3, 1, 3, 2, 1)] + [f"{SITE}/ville/nantes"]
    found = distinct(addresses, Example().read_address)
    assert [lead.external_id for lead in found] == ["3", "1", "2"]
