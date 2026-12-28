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
from scout.core.listing import Kind, Transaction
from scout.core.privacy import scrub
from scout.search.sources import SOURCES
from scout.search.sources.base import Page

SAVED = Path(__file__).parents[2] / "fixtures" / "private"

# Where a person writes the title of each listing, and where some agencies leave it empty.
# Everywhere else, the only one is made by the site: « Maison 5 pièces à Nantes ».
TITLED = {"espaces_atypiques", "expertimo", "iad", "letuc", "megagence", "noovimo", "safti"}
SOMETIMES_TITLED = {"arthurimmo", "cimm", "giboire", "kwfrance", "proprietes_privees"}
# Their addresses hold a reference and no town: the list says where each home is.
PLACED_BY_THE_LIST = {"century21", "cimm", "proprietes_privees"}


def pages() -> Iterator:
    for source in SOURCES:
        index = SAVED / source.info.key / "pages.json"
        saved = json.loads(index.read_text(encoding="utf-8")) if index.exists() else {"pages": ()}
        landed = saved.get("landed", {})  # where the site sends whoever asks for the address
        for number, url in enumerate(filter(source.read_address, saved["pages"])):
            yield pytest.param(source, url, landed.get(url, url), id=f"{source.info.key}-{number}")


@pytest.fixture(scope="module")
def towns():
    return load_towns()


@pytest.mark.parametrize("source", SOURCES, ids=lambda source: source.info.key)
def test_nearly_every_address_says_where_it_is(source, towns):
    if source.info.key in PLACED_BY_THE_LIST:
        pytest.skip("its addresses say no town")
    leads = [one.values[1] for one in pages() if one.values[0] is source]
    lost = [url for url in leads if not towns.of(source.read_address(url).known)]
    assert len(lost) <= len(leads) / 5


@pytest.mark.parametrize(("source", "url", "landed"), list(pages()))
def test_the_essential_is_found_in_a_real_page(source, url, landed, towns):
    name = urlsplit(url).path.strip("/").replace("/", "_") + ".html"
    text = (SAVED / source.info.key / name).read_text(encoding="utf-8")
    key, lead = source.info.key, source.read_address(url)
    try:
        draft = source.read_page(Page(landed, text))
    except PageGoneError:  # sold ones included
        return
    known = draft.known
    if key == "cimm" and known.transaction is Transaction.RENT:  # its list mixes them
        return
    assert draft.external_id == lead.external_id
    assert towns.of(known)
    assert known.kind is (lead.known.kind or known.kind)
    # What is paid at once for an annuity and the first bid of an auction are no price.
    assert known.price or known.sale_forms
    # An agency may forget the area of a plot, and a farm has none to live in.
    assert known.living_area or known.kind in (Kind.LAND, None)
    assert known.land_area or known.kind is not Kind.LAND or key == "giboire"
    if key not in SOMETIMES_TITLED:
        assert bool(draft.title) is (key in TITLED)
    if key in {"iad", "safti"}:  # it ends with a postcode, that the reader takes away
        assert "(" not in draft.title
    nothing_written = "<div>...<br" in text  # what Citya shows for an agency that wrote nothing
    assert (len(scrub(draft.description)) > 80) is not nothing_written
