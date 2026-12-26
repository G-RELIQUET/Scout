"""What Claude makes of the wishes, listing by listing."""

from dataclasses import replace
from datetime import timedelta

import pytest

from scout.core.listing import Channel, ListingDraft
from scout.core.verdict import Finding, Opinion
from scout.store import Store
from tests.fakes import START

LATER = START + timedelta(hours=1)
DRAFT = ListingDraft(
    source="exemple", external_id="A1", channel=Channel.SITE, description="Au calme d'une impasse."
)
CALM = Opinion("calme", Finding.MET, "Au calme")
BRIGHT = Opinion("lumineux", Finding.UNKNOWN)


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.open(tmp_path / "scout.db")


@pytest.fixture
def listing(store):
    return store.listings.save(DRAFT, START).listing


def test_opinions_are_found_by_listing_and_by_wish(store, listing):
    assert store.opinions.save(listing, [CALM, BRIGHT], START)
    other = store.listings.save(replace(DRAFT, external_id="A2"), START).listing
    assert store.opinions.of([listing.id, other.id]) == {
        listing.id: {"calme": CALM, "lumineux": BRIGHT}
    }
    assert store.opinions.of([]) == {}


def test_an_opinion_replaces_the_last_one_on_the_same_wish(store, listing):
    store.opinions.save(listing, [CALM, BRIGHT], START)
    changed = Opinion("calme", Finding.NOT_MET, "une impasse")
    store.opinions.save(listing, [changed], LATER)
    assert store.opinions.of([listing.id])[listing.id] == {"calme": changed, "lumineux": BRIGHT}


def test_an_opinion_goes_with_the_text_that_it_speaks_of(store, listing):
    store.opinions.save(listing, [CALM], START)
    store.listings.save(replace(DRAFT, url="https://agence.example/A1", photos=()), LATER)
    assert store.opinions.of([listing.id]), "its text is the same"
    store.listings.save(replace(DRAFT, title="Maison"), LATER)
    assert store.opinions.of([listing.id]) == {}, "words of its title may prove it"
    titled = store.listings.get(listing.id)
    assert store.opinions.save(titled, [CALM], LATER)
    store.listings.save(replace(DRAFT, description="Sur une route passante."), LATER)
    assert store.opinions.of([listing.id]) == {}
    assert not store.opinions.save(listing, [CALM], LATER), "Claude was shown the other text"
    assert store.opinions.of([listing.id]) == {}
