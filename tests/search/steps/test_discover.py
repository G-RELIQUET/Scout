"""The whole list of a site, compared with what Scout knows of it."""

from datetime import timedelta

import pytest

from scout.core.criteria import Communes, Criterion, Level, OneOf
from scout.core.listing import Channel, Facts, Kind, ListingDraft, Origin
from scout.core.state import RunReport, SourceStatus
from tests.fakes import START
from tests.search.steps.world import DAY, HOUR, NANTES_AND_REZE, REZE

FLAT = Criterion("kind", Level.REQUIRED, OneOf(frozenset({"apartment"})))
IN_REZE = Criterion("cities", Level.REQUIRED, Communes((REZE,)))


# --- What is looked for ---------------------------------------------------------


def test_only_what_an_active_search_asks_for_is_looked_at(world, site):
    world.search(FLAT, IN_REZE)
    world.search(IN_REZE, active=False)
    site.sell("house_in_nantes")
    site.sell("flat_in_nantes", kind="apartment")
    site.sell("house_in_reze", place="reze-44400")
    site.sell("flat_in_reze", kind="apartment", place="reze-44400")
    assert world.collect().found == 2
    assert world.online() == {"house_in_nantes", "flat_in_reze"}


def test_a_listing_is_first_known_by_its_address(world, site):
    world.limit = 0
    advert = site.sell("A1", kind="house-5")
    world.collect()
    listing = world.listing("A1")
    assert (listing.url, listing.first_seen_at, listing.opened_at) == (advert.url, START, None)
    assert listing.known == Facts(kind=Kind.HOUSE, rooms=5, city="nantes", postcode="44000")
    assert {fact.origin for fact in listing.facts} == {Origin.ADDRESS}


def test_a_listing_twice_in_the_list_counts_once(world, site):
    site.adverts["the same"] = site.sell("A1")
    assert world.collect() == RunReport(found=1, opened=1)


def test_the_state_of_the_site_says_how_long_its_list_is(world, site):
    site.sell("A1")
    site.sell("far", place="lyon-69001")
    site.unplaced = 1
    world.collect()
    state = world.state()
    assert (state.surveyed_at, state.listed, state.unplaced) == (START, 3, 1)


# --- What is news ---------------------------------------------------------------


def test_only_what_appears_after_the_first_survey_is_news(world, site):
    site.sell("A1")
    world.collect()
    site.sell("A2")
    world.collect(after=HOUR)
    assert world.listing("A1").starting_stock
    assert not world.listing("A2").starting_stock


def test_a_town_added_to_the_search_brings_what_was_already_online(world, site):
    site.sell("A1", place="reze-44400")
    world.collect()
    world.search(NANTES_AND_REZE, id=1)
    site.sell("A2")
    world.collect(after=HOUR)
    assert world.listing("A1").starting_stock
    assert not world.listing("A2").starting_stock  # the last survey would have shown it
    site.sell("A3", place="reze-44400")
    world.collect(after=HOUR)
    assert not world.listing("A3").starting_stock


# --- What is known already ------------------------------------------------------


def test_a_listing_still_there_is_only_marked_as_seen(world, site, monkeypatch):
    site.sell("A1", "moved")
    world.collect()
    saved, save = [], world.store.listings.save

    def note_and_save(draft, now, **options):
        saved.append(draft.external_id)
        return save(draft, now, **options)

    monkeypatch.setattr(world.store.listings, "save", note_and_save)
    moved = site.sell("moved", kind="house-4")
    world.collect(after=HOUR)
    assert saved == ["moved"]
    assert (world.listing("moved").url, world.listing("moved").known.rooms) == (moved.url, 4)
    assert {world.listing(name).last_seen_at for name in ("A1", "moved")} == {START + HOUR}


def test_a_listing_missing_twice_is_withdrawn_until_it_comes_back(world, site):
    gone = site.sell("A1")
    site.sell("A2")
    world.collect()
    del site.adverts["A1"]
    world.collect(after=HOUR)
    assert world.online() == {"A1", "A2"}  # a site may forget one while it writes its list
    world.collect(after=HOUR)
    assert world.listing("A1").withdrawn_at == START + 2 * HOUR
    assert world.online() == {"A2"}
    site.adverts["A1"] = gone
    assert world.collect(after=HOUR).new == 0
    assert world.online() == {"A1", "A2"}


def test_a_listing_found_by_a_survey_is_not_withdrawn_by_the_next_one(world, site, monkeypatch):
    """It is saved during the survey, which takes a while."""
    now = world.clock.now

    def a_second_later():
        world.clock.computer_sleeps(timedelta(seconds=1))
        return now()

    monkeypatch.setattr(world.clock, "now", a_second_later)
    world.limit = 0
    site.sell("A1", "A2")
    world.collect()
    del site.adverts["A1"]
    world.collect(after=HOUR)
    assert world.online() == {"A1", "A2"}
    world.collect(after=HOUR)
    assert world.online() == {"A2"}


def test_a_page_read_since_the_last_survey_shows_that_its_listing_is_online(world, site):
    site.sell("A1", "A2", "A3")
    world.limit = 0
    world.collect()
    gone = site.adverts.pop("A1")
    world.collect(after=HOUR)
    listing = world.listing("A1")
    world.store.listings.save(
        ListingDraft(source="exemple", external_id="A1", channel=Channel.SITE, url=gone.url),
        world.clock.now(),
        whole_page=True,
    )
    world.collect(after=HOUR)
    assert world.listing("A1").withdrawn_at is listing.withdrawn_at is None
    world.collect(after=HOUR)
    assert world.online() == {"A2", "A3"}


def test_a_listing_that_nobody_looked_for_is_left_as_it_is(world, site):
    world.search(NANTES_AND_REZE, id=1)
    site.sell("A1", "A2", "A3")
    site.sell("around", place="reze-44400")
    world.collect()
    sent = ListingDraft(source="exemple", external_id="sent", channel=Channel.EXTENSION)
    world.store.listings.save(sent, START)  # without an address, no list can tell
    world.search(id=1)
    del site.adverts["A1"], site.adverts["around"]
    for _ in range(2):
        world.collect(after=HOUR)
    assert world.online() == {"A2", "A3", "around", "sent"}


def test_the_address_says_whether_a_listing_was_looked_for(world, site):
    """The site lists it under one town, and its page speaks of another."""
    site.sell("A1", insee=REZE.insee)
    site.sell("A2")
    world.collect()
    assert world.listing("A1").known.insee == REZE.insee
    del site.adverts["A1"]
    for _ in range(2):
        world.collect(after=HOUR)
    assert world.online() == {"A2"}


# --- A list too short to be true ------------------------------------------------


def test_a_list_that_lost_more_than_half_is_not_believed_for_a_day(world, site):
    site.sell("A1", "A2", "A3", "A4", "A5")
    world.collect()
    for name in ("A1", "A2", "A3", "A4"):
        del site.adverts[name]
    site.sell("A6")
    for _ in range(2):  # compared with the last one accepted, not with the last one
        report = world.collect(after=HOUR)
        assert (report.found, len(report.errors)) == (0, 1)
        assert "il y manque plus de la moitié des annonces" in report.errors[0]
        assert world.online() == {"A1", "A2", "A3", "A4", "A5"}
        state = world.state()
        assert (state.status, state.surveyed_at, state.listed) == (SourceStatus.CHANGED, START, 5)
    assert world.collect(after=DAY - 2 * HOUR).errors == ()
    assert world.collect(after=HOUR).errors == ()
    assert world.online() == {"A5", "A6"}
    assert world.state().status is SourceStatus.WORKING


def test_a_list_whose_towns_can_no_longer_be_read_is_never_believed(world, site):
    """The site writes them another way: its listings have not gone."""
    site.sell("A1", "A2", "A3")
    world.collect()
    del site.adverts["A1"], site.adverts["A2"]
    site.unplaced = 2
    for _ in range(2):
        assert len(world.collect(after=2 * DAY).errors) == 1
        assert world.online() == {"A1", "A2", "A3"}
    site.unplaced = 1
    for _ in range(2):
        assert world.collect(after=HOUR).errors == ()
    assert world.online() == {"A3"}


@pytest.mark.parametrize(
    ("counted_before", "counts_now"), [(True, True), (True, False), (False, True)]
)
def test_half_a_list_or_one_without_a_count_is_believed(world, site, counted_before, counts_now):
    site.sell("A1", "A2")
    site.counts = counted_before
    world.collect()
    del site.adverts["A1"]
    if not (counted_before and counts_now):
        del site.adverts["A2"]
    site.counts = counts_now
    for _ in range(2):
        assert world.collect(after=HOUR).errors == ()
    assert world.online() == set(site.adverts)


# --- A site whose addresses say no town -----------------------------------------


def test_the_whole_list_tells_what_is_gone_when_addresses_say_no_town(world, site, monkeypatch):
    """It has listings that Scout doesn't look for, and that must not be taken for withdrawn."""
    world.search(NANTES_AND_REZE, id=1)
    site.sell("A1", "A2", "A3")
    site.sell("around", "sold_around", place="reze-44400")
    world.collect()
    monkeypatch.setattr(site, "names_the_town", False)
    world.search(id=1)
    del site.adverts["A1"], site.adverts["sold_around"]
    for _ in range(2):
        world.collect(after=HOUR)
    assert world.online() == {"A2", "A3", "around"}
    # Seen, though not looked for.
    assert world.listing("around").last_seen_at == START + 2 * HOUR


# --- The prices of the list -----------------------------------------------------


def test_a_price_that_drops_in_the_list_brings_back_a_home_too_dear(world, site):
    site.sell("A1", listed_price=400_000)
    assert world.collect().opened == 0
    site.sell("A1", listed_price=340_000, price=340_000)
    assert world.collect(after=HOUR).opened == 1
    listing = world.listing("A1")
    assert [change.price for change in listing.prices] == [400_000, 340_000]
    assert listing.starting_stock


def test_a_price_that_drops_in_the_list_counts_before_the_page_is_read_again(world, site):
    site.sell("A1", listed_price=349_000, price=349_000)
    world.collect()
    world.limit = 0
    site.sell("A1", listed_price=330_000, price=330_000)
    world.collect(after=HOUR)
    listing = world.listing("A1")
    assert (listing.known.price, listing.prices[-1].price) == (330_000, 330_000)


def test_a_list_that_repeats_its_price_does_not_hide_the_one_of_the_page(world, site):
    """The page is more precise, and was read later."""
    site.sell("A1", listed_price=349_000, price=345_000)
    world.collect()
    site.sell("A1", kind="house-4", listed_price=349_000, price=345_000)  # another address
    world.limit = 0
    world.collect(after=HOUR)
    assert world.listing("A1").known.price == 345_000
