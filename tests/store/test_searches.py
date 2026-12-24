from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from scout.core.criteria import Between, Criterion, Level, OneOf, Place, Search, Within, Words
from scout.core.errors import CriteriaError
from scout.core.listing import Channel, ListingDraft
from scout.store import Store
from scout.store.database import Database
from tests.fakes import START

LATER = START + timedelta(hours=1)
HOUSE = Search(
    name="Maison inventée",
    criteria=(
        Criterion("kind", Level.REQUIRED, OneOf(frozenset({"house"}))),
        Criterion("radius", Level.REQUIRED, Within(Place("Nantes", 47.2184, -1.5536), 20)),
        Criterion("price", Level.REQUIRED, Between(maximum=350_000), strict=True),
        Criterion("words", Level.IGNORED, Words()),
    ),
    wishes=("au calme", "pas de lotissement"),
)
FLAT = replace(HOUSE, name="Appartement inventé", active=False)


@pytest.fixture
def path(tmp_path) -> Path:
    return tmp_path / "scout.db"


@pytest.fixture
def store(path) -> Store:
    return Store.open(path)


def test_a_search_is_created_then_found_whole(store):
    saved = store.searches.save(HOUSE, START)
    assert saved.id is not None
    assert saved == HOUSE
    found = store.searches.get(saved.id)
    assert (found, found.id) == (HOUSE, saved.id)
    assert store.searches.get(saved.id + 1) is None


def test_a_search_with_an_id_is_replaced(store):
    first = store.searches.save(HOUSE, START)
    second = store.searches.save(FLAT, START)
    changed = replace(first, name="Longère inventée", wishes=(), active=False)
    assert store.searches.save(changed, LATER).id == first.id
    assert store.searches.all() == [changed, FLAT]
    assert [search.id for search in store.searches.all()] == [first.id, second.id]


def test_only_active_ones_on_request(store):
    store.searches.save(FLAT, START)
    store.searches.save(HOUSE, START)
    assert store.searches.all() == [FLAT, HOUSE]
    assert store.searches.all(active_only=True) == [HOUSE]


def test_since_when_one_is_active_and_when_they_last_changed(store):
    assert (store.searches.active_since(), store.searches.changed_at()) == (None, None)
    flat = store.searches.save(FLAT, START)
    assert (store.searches.active_since(), store.searches.changed_at()) == (None, START)
    house = store.searches.save(HOUSE, LATER)
    assert (store.searches.active_since(), store.searches.changed_at()) == (LATER, LATER)
    modified = replace(house, name="Une autre maison")
    store.searches.save(modified, LATER + timedelta(days=1))
    assert store.searches.active_since() == LATER, "modified, it is still the same search"
    store.searches.save(house, LATER)
    store.searches.save(replace(flat, name="Studio inventé"), START)
    assert store.searches.changed_at() == LATER, "the last change of all, not of the last one"
    store.searches.delete(house.id)
    assert store.searches.active_since() is None


def test_a_search_that_can_not_run_is_refused_with_everything_to_fix(store):
    nameless = replace(HOUSE, name=" ", criteria=())
    with pytest.raises(CriteriaError) as problem:
        store.searches.save(nameless, START)
    assert str(problem.value) == nameless.problems()[0].text
    assert problem.value.problems == tuple(nameless.problems())
    assert store.searches.all() == []


def test_a_search_deleted_meanwhile_is_not_created_again(store):
    saved = store.searches.save(HOUSE, START)
    store.searches.delete(saved.id)
    with pytest.raises(CriteriaError, match="n'existe plus"):
        store.searches.save(saved, LATER)
    assert store.searches.all() == []


def test_deleting_a_search_keeps_listings_and_choices(store, path):
    kept, deleted = store.searches.save(HOUSE, START), store.searches.save(FLAT, START)
    draft = ListingDraft(source="exemple", external_id="A1", channel=Channel.SITE)
    home = store.listings.save(draft, START).listing
    with Database(path).write() as connection:
        connection.executemany(
            "INSERT INTO matches (search_id, property_id, outcome, judgments, judged_at)"
            " VALUES (?, ?, 'kept', '[]', '2026-12-23T09:00:00Z')",
            [(kept.id, home.property_id), (deleted.id, home.property_id)],
        )
        connection.execute(
            "INSERT INTO decisions (property_id, choice, note, decided_at)"
            " VALUES (?, 'kept', 'à visiter', '2026-12-23T09:00:00Z')",
            (home.property_id,),
        )

    store.searches.delete(deleted.id)
    assert store.searches.all() == [HOUSE]
    assert store.listings.get(home.id) == home
    with Database(path).read() as connection:
        matches = connection.execute("SELECT search_id FROM matches").fetchall()
        decisions = connection.execute("SELECT note FROM decisions").fetchall()
    assert [row["search_id"] for row in matches] == [kept.id]
    assert [row["note"] for row in decisions] == ["à visiter"]
