from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from scout.core.errors import StoreError
from scout.core.listing import Channel, Fact, Facts, ListingDraft, Origin
from scout.store import Store
from scout.store.database import Database
from scout.store.listings import Listings, PricePoint
from tests.fakes import START

FIELD, TEXT, ADDRESS = Origin.FIELD, Origin.TEXT, Origin.ADDRESS
LATER = START + timedelta(hours=2)

BARE = ListingDraft(source="exemple", external_id="A1", channel=Channel.SITE)
FULL = replace(
    BARE,
    url="https://agence.example/annonces/A1",
    title="Maison inventée",
    description="Maison de ville avec jardin, à rafraîchir.",
    published_at=START - timedelta(days=2),
    facts=(
        Fact("kind", "house", FIELD),
        Fact("price", 350_000, FIELD),
        Fact("living_area", 92.5, FIELD),
        Fact("outdoor_spaces", ["terrace", "balcony"], FIELD),
        Fact("garden", True, TEXT, "avec jardin"),
        Fact("condition", "to_refresh", TEXT, "à rafraîchir"),
        Fact("city", "Nantes", ADDRESS),
    ),
)


def priced(price: int, origin: Origin = FIELD) -> ListingDraft:
    return replace(BARE, facts=(Fact("price", price, origin),))


@pytest.fixture
def path(tmp_path) -> Path:
    return tmp_path / "scout.db"


@pytest.fixture
def listings(path) -> Listings:
    return Store.open(path).listings


@pytest.fixture
def mark(path):
    """Fill a date that another part of Scout writes."""

    def write(column: str, listing_id: int) -> None:
        with Database(path).write() as connection:
            connection.execute(
                f"UPDATE listings SET {column} = '2026-12-23T10:00:00Z' WHERE id = ?", (listing_id,)
            )

    return write


# --- The first time -------------------------------------------------------------


def test_a_new_listing_is_kept_whole(listings):
    saved = listings.save(FULL, START, starting_stock=True)
    assert (saved.is_new, saved.previous_price) == (True, None)
    listing = saved.listing
    for name in ("source", "external_id", "channel", "url", "title", "description", "published_at"):
        assert getattr(listing, name) == getattr(FULL, name)
    assert set(listing.facts) == set(FULL.facts)
    assert listing.known == FULL.known
    assert (listing.first_seen_at, listing.last_seen_at) == (START, START)
    assert (listing.opened_at, listing.read_at, listing.withdrawn_at) == (None, None, None)
    assert listing.starting_stock is True
    assert listings.get(listing.id) == listings.find("exemple", "A1") == listing


def test_each_listing_gets_its_own_property(listings):
    drafts = [FULL, replace(FULL, external_id="A2"), replace(FULL, source="autre")]
    saved = [listings.save(draft, START) for draft in drafts]
    assert all(one.is_new for one in saved)
    assert len({one.listing.id for one in saved}) == 3
    assert len({one.listing.property_id for one in saved}) == 3
    assert saved[0].listing.starting_stock is False


def test_an_unknown_listing(listings):
    assert listings.get(42) is None
    assert listings.find("exemple", "A1") is None
    assert listings.prices(42) == []


def test_a_listing_is_saved_whole_or_not_at_all(listings, path):
    with Database(path).write() as connection:
        connection.execute("DROP TABLE prices")  # where the last thing is written
    with pytest.raises(StoreError):
        listings.save(FULL, START)
    assert listings.find("exemple", "A1") is None


def test_the_same_new_listing_from_several_sides_at_once(listings):
    with ThreadPoolExecutor(8) as threads:
        saved = list(threads.map(lambda _: listings.save(FULL, START), range(16)))
    assert sum(one.is_new for one in saved) == 1
    assert len({one.listing.property_id for one in saved}) == 1


# --- After that -----------------------------------------------------------------


def test_a_listing_seen_again_is_the_same_one_and_online(listings, mark):
    first = listings.save(FULL, START, starting_stock=True).listing
    mark("withdrawn_at", first.id)
    assert listings.get(first.id).withdrawn_at is not None
    again = listings.save(FULL, LATER)
    assert not again.is_new
    assert again.listing == replace(first, last_seen_at=LATER)
    assert listings.get(first.id) == again.listing


def test_a_bare_address_erases_nothing(listings, mark):
    listing = listings.save(FULL, START).listing
    mark("read_at", listing.id)
    before = listings.get(listing.id)
    assert listings.save(BARE, LATER).listing == replace(before, last_seen_at=LATER)


def test_what_the_draft_carries_replaces_what_was_known(listings):
    before = listings.save(FULL, START).listing
    news = {
        "channel": Channel.EXTENSION,
        "url": "https://agence.example/annonces/A1-bis",
        "title": "Maison inventée, prix en baisse",
        "description": "Maison de ville, refaite.",
        "published_at": START,
    }
    after = listings.save(replace(BARE, **news), LATER).listing
    assert {name: getattr(after, name) for name in news} == news
    assert (after.id, after.property_id) == (before.id, before.property_id)


def test_an_alert_completes_what_a_page_said(listings):
    before = listings.save(FULL, START, whole_page=True).listing
    after = listings.save(priced(335_000), LATER).listing
    assert after.known == replace(before.known, price=335_000)
    assert after.opened_at == before.opened_at == START


def test_a_page_read_again_drops_what_it_no_longer_says(listings):
    listings.save(FULL, START, whole_page=True)
    fields = (Fact("price", 350_000, FIELD), Fact("rooms", 5, FIELD))
    after = listings.save(replace(BARE, facts=fields), LATER, whole_page=True).listing
    others = {fact for fact in FULL.facts if fact.origin is not FIELD}
    assert set(after.facts) == {*fields, *others}
    assert after.opened_at == LATER


def test_a_fact_given_twice_counts_as_in_the_draft(listings):
    twice = replace(BARE, facts=(Fact("rooms", 4, FIELD), Fact("rooms", 5, FIELD)))
    assert listings.save(twice, START).listing.known == twice.known == Facts(rooms=5)


def test_a_different_description_drops_what_was_read_in_the_old_one(listings, mark):
    listing = listings.save(FULL, START).listing
    mark("read_at", listing.id)
    after = listings.save(replace(BARE, description="Maison refaite."), LATER).listing
    assert after.read_at is None
    assert set(after.facts) == {fact for fact in FULL.facts if fact.origin is not TEXT}


def test_a_different_description_may_bring_its_own_reading(listings, mark):
    listing = listings.save(FULL, START).listing
    mark("read_at", listing.id)
    reading = Fact("condition", "renovated", TEXT, "refaite")
    draft = replace(BARE, description="Maison refaite.", facts=(reading,))
    after = listings.save(draft, LATER).listing
    assert after.read_at is not None
    assert [fact for fact in after.facts if fact.origin is TEXT] == [reading]


def test_the_same_description_stays_read(listings, mark):
    listing = listings.save(FULL, START).listing
    mark("read_at", listing.id)
    after = listings.save(replace(FULL, facts=()), LATER).listing
    assert after.read_at is not None
    assert set(after.facts) == set(FULL.facts)


def test_only_a_price_that_moves_enters_the_history(listings):
    listing = listings.save(priced(350_000), START).listing
    assert listings.save(priced(350_000), LATER).previous_price is None
    assert listings.save(priced(335_000), LATER).previous_price == 350_000
    assert listings.save(BARE, LATER).previous_price is None
    assert listings.save(priced(340_000), LATER).previous_price == 335_000
    assert listings.prices(listing.id) == [
        PricePoint(350_000, START),
        PricePoint(335_000, LATER),
        PricePoint(340_000, LATER),
    ]


def test_a_first_price_is_not_a_change(listings):
    listing = listings.save(BARE, START).listing
    assert listings.prices(listing.id) == []
    assert listings.save(priced(350_000), LATER).previous_price is None
    assert listings.prices(listing.id) == [PricePoint(350_000, LATER)]


def test_a_less_trusted_price_does_not_look_like_a_drop(listings):
    listing = listings.save(priced(350_000), START).listing
    saved = listings.save(priced(300_000, ADDRESS), LATER)
    assert saved.listing.known.price == 350_000
    assert saved.previous_price is None
    assert listings.prices(listing.id) == [PricePoint(350_000, START)]
