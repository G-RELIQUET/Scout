"""The drawn photos of the demonstration."""

from itertools import product
from urllib.parse import unquote
from xml.etree import ElementTree

import pytest

from scout.core.listing import Kind
from scout.demo_photos import addresses, drawn

YEARS = (1880, 1925, 1936, 1967, 2004, 2019)  # one for each style of house


def photos(kind=Kind.HOUSE, year=1936, name="home", garden=True, pool=False) -> tuple[str, ...]:
    return addresses(kind, year, garden=garden, pool=pool, name=name)


def shapes(address: str) -> list[ElementTree.Element]:
    head, _, drawing = drawn(address).partition(",")
    assert head == "data:image/svg+xml"
    svg = ElementTree.fromstring(unquote(drawing))
    assert svg.get("viewBox") == "0 0 800 600"
    return list(svg)


@pytest.mark.parametrize("kind", [kind for kind in Kind if kind is not Kind.OTHER])
def test_every_photo_can_be_drawn(kind):
    around = [(True, True), (True, False), (False, False)]
    for year, (garden, pool) in product((0, *YEARS), around):
        taken = photos(kind, year, garden=garden, pool=pool)
        assert len(taken) == (4 if kind in (Kind.HOUSE, Kind.APARTMENT) else 1)
        assert all(address.startswith("https://") for address in taken)
        assert all(len(shapes(address)) > 10 for address in taken)


def test_a_home_always_looks_the_same_and_unlike_the_others():
    assert drawn(photos()[0]) == drawn(photos()[0])
    assert len({drawn(address) for address in photos()}) == 4
    assert len({drawn(photos(name=name)[0]) for name in "abcdefgh"}) > 4
    assert len({drawn(photos(year=year)[0]) for year in YEARS}) == len(YEARS)


def test_the_photo_of_a_real_site_is_left_as_it_is():
    address = "https://images.example/house/1936/garden/home/1.jpg"
    assert drawn(address) == address
