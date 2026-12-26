"""Real pages, on the computer of whoever has saved some. They never enter the repository.

Nothing here tells what a listing holds: only that each reader finds the essential in it.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from scout.core.errors import PageGoneError
from scout.core.geo import load_towns
from scout.core.listing import Kind
from scout.core.privacy import scrub
from scout.search.sources import SOURCES
from scout.search.sources.base import Page

SAVED = Path(__file__).parents[2] / "fixtures" / "private"


def pages() -> Iterator:
    for source in SOURCES:
        index = SAVED / source.info.key / "pages.json"
        urls = json.loads(index.read_text(encoding="utf-8"))["pages"] if index.exists() else ()
        for number, url in enumerate(filter(source.read_address, urls)):
            yield pytest.param(source, url, id=f"{source.info.key}-{number}")


@pytest.fixture(scope="module")
def towns():
    return load_towns()


@pytest.mark.parametrize(("source", "url"), list(pages()))
def test_the_essential_is_found_in_a_real_page(source, url, towns):
    name = urlsplit(url).path.strip("/").replace("/", "_") + ".html"
    text = (SAVED / source.info.key / name).read_text(encoding="utf-8")
    lead = source.read_address(url)
    assert towns.of(lead.known), "the address does not say where it is"
    try:
        draft = source.read_page(Page(url, text))
    except PageGoneError:
        return
    known = draft.known
    assert draft.external_id == lead.external_id
    assert towns.of(known)
    assert known.kind is lead.known.kind
    assert known.price
    assert known.land_area if known.kind is Kind.LAND else known.living_area
    assert bool(draft.title) is (source.info.key in {"iad", "safti"})  # who has a real one
    assert "(" not in draft.title  # nor a postcode
    nothing_written = "<div>...<br" in text  # what Citya shows for an agency that wrote nothing
    assert (len(scrub(draft.description)) > 100) is not nothing_written
