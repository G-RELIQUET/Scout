"""The searches made town by town, on the sites whose addresses say no town."""

from datetime import timedelta

import pytest

from scout.store import Store
from scout.store.town_pages import TownMemory
from tests.fakes import START

LATER = START + timedelta(days=1)
NANTES, REZE = "maison 44109", "maison 44143"
ADDRESS = "https://exemple.example/maisons/nantes"


@pytest.fixture
def towns(tmp_path):
    return Store.open(tmp_path / "scout.db").town_pages


def test_a_search_never_made_has_no_memory(towns):
    assert towns.want("exemple", [NANTES, REZE]) == {NANTES: TownMemory(), REZE: TownMemory()}
    assert towns.want("exemple", []) == {}


def test_what_a_search_showed_is_remembered(towns):
    towns.want("exemple", [NANTES])
    towns.read("exemple", NANTES, START, address=ADDRESS, found=12, unplaced=2, unlisted={"B", "A"})
    towns.failed("exemple", NANTES, LATER)
    memory = TownMemory(tried_at=LATER, read_at=START, address=ADDRESS, found=12)
    assert towns.want("exemple", [NANTES]) == {NANTES: memory}
    assert towns.unlisted("exemple") == {"A", "B"}
    towns.read("exemple", NANTES, LATER, address=None, found=0)
    assert towns.want("exemple", [NANTES])[NANTES] == TownMemory(tried_at=LATER, read_at=LATER)
    assert towns.unlisted("exemple") == set()


def test_a_search_given_up_starts_anew_when_it_comes_back(towns):
    towns.want("exemple", [NANTES, REZE])
    towns.read("exemple", REZE, START, address=ADDRESS, found=1, unplaced=1, unlisted={"A"})
    towns.want("exemple", [NANTES])
    assert towns.unlisted("exemple") == {"A"}  # still for sale there, as far as anyone knows
    assert (towns.unplaced("exemple"), towns.progress()) == (0, {"exemple": (0, 1)})
    assert towns.want("exemple", [NANTES, REZE])[REZE] == TownMemory()
    assert towns.want("exemple", [NANTES, REZE])[REZE].read_at is None


def test_each_site_has_its_own_searches(towns):
    for site in ("exemple", "autre"):
        towns.want(site, [NANTES, REZE])
        towns.read(site, NANTES, START, address=ADDRESS, found=3, unplaced=2, unlisted={site})
    towns.failed("autre", NANTES, LATER)
    assert towns.unlisted("exemple") == {"exemple"}
    assert towns.unplaced("exemple") == 2
    assert towns.progress() == {"exemple": (1, 2), "autre": (0, 2)}
