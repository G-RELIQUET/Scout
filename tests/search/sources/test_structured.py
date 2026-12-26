import time
from contextlib import suppress

import pytest
from bs4.builder import ParserRejectedMarkup

from scout.core.errors import SiteChangedError
from scout.search.sources import structured
from scout.search.sources.structured import dig, embedded_json, json_ld, of_type, read_html

HOUSE = {"@type": "House", "name": "Maison inventée", "offers": {"price": 350000}}


def page(*blocks: str) -> str:
    scripts = "".join(f'<script type="application/ld+json">{block}</script>' for block in blocks)
    return f"<!DOCTYPE html><html><head>{scripts}</head><body><p>Maison</p></body></html>"


def objects(*blocks: str) -> list:
    return json_ld(read_html(page(*blocks)))


# --- JSON-LD --------------------------------------------------------------------


def test_every_object_comes_in_the_order_of_the_page():
    assert objects('{"a": 1}', '[{"a": 2}, {"a": 3}]', '{"a": 4}') == [
        {"a": 1},
        {"a": 2},
        {"a": 3},
        {"a": 4},
    ]


def test_a_graph_is_opened_and_what_is_deeper_stays_where_it_is():
    graph = '{"@context": "https://schema.org", "@graph": [{"a": {"b": 1}}, {"c": [{"d": 2}]}]}'
    assert objects(graph) == [{"a": {"b": 1}}, {"c": [{"d": 2}]}]
    assert objects('[{"@graph": {"a": 1}}]') == [{"a": 1}]


def test_raw_line_breaks_inside_the_texts_do_no_harm():
    assert objects('{"description": "Belle maison.\r\n\tJardin."}') == [
        {"description": "Belle maison.\r\n\tJardin."}
    ]


@pytest.mark.parametrize("block", ['<!-- {"a": 1} -->', '<!--\n{"a": 1};\n//-->', '\n{"a": 1};\n'])
def test_what_sites_put_around_the_json_does_no_harm(block):
    assert objects(block) == [{"a": 1}]


@pytest.mark.parametrize("block", ["", "{'a': 1}", '{"a": 1,}', '{"a": ', "[" * 100_000, "5"])
def test_a_block_that_is_not_an_object_is_skipped_alone(block):
    assert objects('{"a": 1}', block, '{"a": 2}') == [{"a": 1}, {"a": 2}]


def test_only_the_blocks_for_search_engines_are_read():
    html = """
        <script type="application/json">{"a": 1}</script>
        <script>{"a": 2}</script>
        <script type="Application/LD+JSON; charset=utf-8">{"a": 3}</script>
    """
    assert json_ld(read_html(html)) == [{"a": 3}]


# --- Finding one's way ----------------------------------------------------------


def test_the_first_object_of_one_of_these_types_is_found():
    crumbs, listing = {"@type": "BreadcrumbList"}, {"@type": ["RealEstateListing", "Product"]}
    items = [{"name": "sans type"}, {"@type": 5}, crumbs, listing, HOUSE]
    assert of_type(items, "House", "Product") is listing
    assert of_type(items, "HOUSE") is HOUSE
    assert of_type(items, "Apartment") is None


def test_a_path_leads_to_its_value():
    item = {"offers": [{"price": 350000}], "name": "Maison"}
    assert dig(item, "offers", 0, "price") == 350000
    assert dig(item) is item


@pytest.mark.parametrize(
    "path",
    [("price",), ("offers", 1), ("offers", "price"), ("name", 0), ("name", "x"), (0,), ("a", "b")],
)
def test_a_path_that_leads_nowhere_gives_none(path):
    assert dig({"offers": [{"price": 350000}], "name": "Maison"}, *path) is None


def test_a_search_that_found_nothing_can_be_dug_too():
    assert dig(of_type([], "House"), "offers", "price") is None


# --- JSON elsewhere in the page -------------------------------------------------


def test_json_is_read_in_the_text_of_the_first_element_that_matches():
    html = '<script id="state">{"price": 350000}</script><script id="state">{"price": 1}</script>'
    assert embedded_json(read_html(html), "script#state") == {"price": 350000}


def test_json_is_read_in_an_attribute():
    soup = read_html('<main data-listing=\'{"price": 350000}\' data-rooms="5"></main>')
    assert embedded_json(soup, "main", "data-listing") == {"price": 350000}
    assert embedded_json(soup, "main[data-rooms]", "data-rooms") == 5


@pytest.mark.parametrize(
    ("selector", "attribute"),
    [("aside", None), ("main", None), ("main", "id"), ("main", "class"), ("main", "data-none")],
)
def test_what_is_not_json_is_none(selector, attribute):
    soup = read_html('<main id="page" class="5">window.state = {"price": 350000}</main>')
    assert embedded_json(soup, selector, attribute) is None


# --- The page itself ------------------------------------------------------------


def test_a_page_is_read_even_badly_written():
    assert read_html("<p>Belle <b>maison</p>").select_one("b").get_text() == "maison"


@pytest.mark.parametrize("piece", ["<a x", "<!-- >", "<![CDATA[", "</", "<?", '<a x="', "&#", "<"])
def test_a_page_written_to_be_read_for_hours_is_given_up(piece, monkeypatch):
    """Some of them are read at once by the latest versions of Python: that is fine too."""
    monkeypatch.setattr(structured, "_LONGEST_READING", 0.2)
    start = time.process_time()
    with suppress(SiteChangedError):
        read_html(piece * (400_000 // len(piece)))
    assert time.process_time() - start < 5


def test_the_time_of_a_page_is_watched_from_one_end_to_the_other(monkeypatch):
    """By a method that Python does not document: this fails the day it goes away."""
    monkeypatch.setattr(structured, "_LONGEST_READING", -1)
    with pytest.raises(SiteChangedError, match="illisible"):
        read_html("<p>Maison</p>")


def test_a_page_that_the_parser_rejects_is_a_change_of_the_site(monkeypatch):
    def reject(*_):  # which pages are rejected depends on the version of Python
        raise ParserRejectedMarkup("unknown status keyword")

    monkeypatch.setattr(structured, "BeautifulSoup", reject)
    with pytest.raises(SiteChangedError, match="illisible"):
        read_html("<![maison[ jardin")
