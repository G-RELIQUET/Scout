from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from scout.core.decision import Choice, Decision
from scout.core.errors import StoreError
from scout.core.listing import Channel, Fact, Facts, ListingDraft, Origin, PricePoint
from scout.core.privacy import REMOVED
from scout.store import Store
from scout.store.database import Database
from scout.store.listings import Known, Listings
from tests.fakes import START

FIELD, TEXT, WORDS, ADDRESS = Origin.FIELD, Origin.TEXT, Origin.WORDS, Origin.ADDRESS
LATER = START + timedelta(hours=2)

BARE = ListingDraft(source="exemple", external_id="A1", channel=Channel.SITE)
FULL = replace(
    BARE,
    url="https://agence.example/annonces/A1",
    title="Maison inventée",
    description="Maison de ville avec jardin, à rafraîchir.",
    published_at=START - timedelta(days=2),
    photos=("https://photos.example/1.jpg", "https://photos.example/2.jpg"),
    facts=(
        Fact("kind", "house", FIELD),
        Fact("price", 350_000, FIELD),
        Fact("living_area", 92.5, FIELD),
        Fact("outdoor_spaces", ["terrace", "balcony"], FIELD),
        Fact("garden", True, TEXT, "avec jardin"),
        Fact("condition", "to_refresh", TEXT, "à rafraîchir"),
        Fact("detached", False, WORDS, "maison mitoyenne"),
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
    assert saved.is_new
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
        "photos": ("https://photos.example/3.jpg",),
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
    after = listings.save(replace(FULL, facts=fields), LATER, whole_page=True).listing
    others = {fact for fact in FULL.facts if fact.origin not in (FIELD, WORDS)}
    assert set(after.facts) == {*fields, *others}
    assert after.opened_at == LATER


def test_no_way_to_reach_someone_enters_the_database(listings):
    quote = Fact("condition", "good", TEXT, "bon état, 06 12 34 56 78")
    draft = replace(
        BARE,
        title="Maison, appelez le 02.40.11.22.33",
        description="Maison de 92 m² à 350 000 €. Écrire à agent@agence.example.",
        facts=(quote,),
    )
    saved = listings.save(draft, START).listing
    everything = f"{saved.title} {saved.description} {saved.facts[0].quote}"
    assert everything.count(REMOVED) == 3
    assert "350 000 €" in saved.description
    assert not any(secret in everything for secret in ("34 56", "11.22", "agent@"))


def test_half_an_emoji_or_a_phone_number_hides_nowhere(listings):
    """Some sites cut a text in the middle of an emoji. Such a half can't be sent to a page."""
    half = "\ud83c"
    draft = replace(
        BARE,
        title=f"Maison {half}",
        description=f"Avec jardin {half}",
        photos=(f"https://photos.example/{half}1.jpg",),
        facts=(
            Fact("city", f"Nantes {half}06 12 34 56 78", FIELD),
            Fact("garden", True, TEXT, f"jardin {half}"),
        ),
    )
    saved = listings.save(draft, START).listing
    assert (saved.title, saved.description) == ("Maison ", "Avec jardin ")
    assert saved.photos == ("https://photos.example/1.jpg",)
    assert saved.known.city == f"Nantes {REMOVED}"
    assert [fact.quote for fact in saved.facts if fact.name == "garden"] == ["jardin "]


def test_a_text_seen_again_with_its_contacts_is_the_same_text(listings, mark):
    draft = replace(BARE, description="Maison refaite. Tél. 06 12 34 56 78.")
    listing = listings.save(draft, START).listing
    mark("read_at", listing.id)
    assert listings.save(draft, LATER).listing.read_at is not None


def test_a_fact_given_twice_counts_as_in_the_draft(listings):
    twice = replace(BARE, facts=(Fact("rooms", 4, FIELD), Fact("rooms", 5, FIELD)))
    assert listings.save(twice, START).listing.known == twice.known == Facts(rooms=5)


def test_a_different_description_drops_what_was_read_in_the_old_one(listings, mark):
    listing = listings.save(FULL, START).listing
    mark("read_at", listing.id)
    after = listings.save(replace(BARE, description="Maison refaite."), LATER).listing
    assert after.read_at is None
    assert {fact.origin for fact in after.facts} == {FIELD, ADDRESS}


def test_a_different_description_may_bring_its_own_reading(listings, mark):
    listing = listings.save(FULL, START).listing
    mark("read_at", listing.id)
    reading = Fact("condition", "renovated", TEXT, "refaite")
    draft = replace(BARE, description="Maison refaite.", facts=(reading,))
    after = listings.save(draft, LATER).listing
    assert after.read_at is not None
    assert [fact for fact in after.facts if fact.origin in (TEXT, WORDS)] == [reading]


def test_words_found_in_a_different_description_are_not_a_reading(listings, mark):
    listing = listings.save(FULL, START).listing
    mark("read_at", listing.id)
    found = Fact("detached", True, WORDS, "Maison individuelle")
    draft = replace(BARE, description="Maison individuelle.", facts=(found,))
    after = listings.save(draft, LATER).listing
    assert after.read_at is None, "Claude still has to read it"
    assert [fact for fact in after.facts if fact.origin in (TEXT, WORDS)] == [found]


@pytest.mark.parametrize("texts", [{}, {"title": "Maison à vendre"}, {"description": "Maison."}])
def test_a_page_without_its_text_keeps_what_was_read_in_it(listings, texts):
    """The page could not be read this time. The text is still shown, and still true."""
    found = Fact("detached", True, WORDS, "maison individuelle")
    whole = replace(
        BARE, title="Maison individuelle", description="Une maison individuelle.", facts=(found,)
    )
    listings.save(whole, START, whole_page=True)
    after = listings.save(replace(BARE, **texts), LATER, whole_page=True).listing
    assert (found in after.facts) is ("description" not in texts), "a new text starts afresh"


def test_words_no_longer_in_the_title_are_dropped(listings):
    found = Fact("detached", True, WORDS, "Maison individuelle")
    listings.save(
        replace(BARE, title="Maison individuelle", facts=(found,)), START, whole_page=True
    )
    after = listings.save(replace(BARE, title="Maison"), LATER, whole_page=True).listing
    assert after.facts == ()


def test_the_same_description_stays_read(listings, mark):
    listing = listings.save(FULL, START).listing
    mark("read_at", listing.id)
    after = listings.save(replace(FULL, facts=()), LATER).listing
    assert after.read_at is not None
    assert set(after.facts) == set(FULL.facts)


def test_only_a_price_that_moves_enters_the_history(listings):
    listing = listings.save(priced(350_000), START).listing
    for draft in (priced(350_000), priced(335_000), BARE, priced(340_000)):
        listings.save(draft, LATER)
    assert listings.get(listing.id).prices == (
        PricePoint(350_000, START),
        PricePoint(335_000, LATER),
        PricePoint(340_000, LATER),
    )


def test_a_first_price_is_not_a_change(listings):
    listing = listings.save(BARE, START).listing
    assert listings.get(listing.id).prices == ()
    listings.save(priced(350_000), LATER)
    assert listings.get(listing.id).prices == (PricePoint(350_000, LATER),)


def test_a_less_trusted_price_does_not_look_like_a_drop(listings):
    listing = listings.save(priced(350_000), START).listing
    saved = listings.save(priced(300_000, ADDRESS), LATER)
    assert saved.listing.known.price == 350_000
    assert listings.get(listing.id).prices == (PricePoint(350_000, START),)


def test_a_survey_compares_with_everything_the_source_gave(listings):
    kept = listings.save(FULL, START).listing
    gone = listings.save(replace(BARE, external_id="B2"), START).listing
    listings.save(replace(BARE, source="autre"), START)
    listings.withdraw([gone.id], LATER)
    assert listings.known("exemple") == {
        "A1": Known(kept.id, FULL.url, online=True),
        "B2": Known(gone.id, None, online=False),
    }


def test_listings_online_are_counted_by_source(listings):
    for source, name in (("safti", "A1"), ("safti", "A2"), ("orpi", "A1")):
        listings.save(replace(BARE, source=source, external_id=name), START)
    listings.withdraw([listings.find("safti", "A2").id], LATER)
    assert listings.online_by_source() == {"orpi": 1, "safti": 1}


def test_a_withdrawn_listing_keeps_its_first_date_and_may_come_back(listings):
    listing = listings.save(FULL, START).listing
    listings.withdraw([listing.id], LATER)
    listings.withdraw([listing.id], LATER + timedelta(days=1))
    assert listings.get(listing.id).withdrawn_at == LATER
    listings.still_online([listing.id], LATER + timedelta(days=2))
    back = listings.get(listing.id)
    assert back.withdrawn_at is None
    assert back.last_seen_at == LATER + timedelta(days=2)
    assert back.facts == listing.facts


def test_a_page_that_says_sold_is_believed_against_the_list_of_its_site(listings):
    listing = listings.save(FULL, START, whole_page=True).listing
    listings.close(listing.id, LATER)
    assert listings.get(listing.id).withdrawn_at == LATER
    for days in (1, 6):
        listings.still_online([listing.id], LATER + timedelta(days=days))
        assert listings.get(listing.id).withdrawn_at == LATER
        assert not listings.known("exemple")["A1"].online


def test_a_sale_that_fell_through_is_looked_at_again_after_a_week(listings):
    listing = listings.save(FULL, START, whole_page=True).listing
    listings.close(listing.id, LATER)
    back = LATER + timedelta(days=8)
    listings.still_online([listing.id], back)
    assert listings.get(listing.id).withdrawn_at is None
    assert [one.id for one in listings.unopened("exemple")] == [listing.id]
    listings.save(FULL, back, whole_page=True)
    listings.still_online([listing.id], back + timedelta(hours=2))
    assert listings.get(listing.id).opened_at == back, "it is open and stays so"


@pytest.mark.parametrize(
    ("choice", "comes_back"),
    [
        (Choice.DISCARDED, False),
        (Choice.GIVEN_UP, False),
        (Choice.TO_CONTACT, True),
        (Choice.VISITED, True),
    ],
)
def test_what_the_user_gave_up_stays_sold(tmp_path, choice, comes_back):
    """Nobody would open it again: it would be said to be for sale for good."""
    store = Store.open(tmp_path / "scout.db")
    listing = store.listings.save(FULL, START, whole_page=True).listing
    store.decisions.save(listing.property_id, Decision(choice=choice, decided_at=START))
    store.listings.close(listing.id, LATER)
    store.listings.still_online([listing.id], LATER + timedelta(days=8))
    after = store.listings.get(listing.id)
    assert (after.withdrawn_at is None, after.opened_at is None) == (comes_back, comes_back)


def test_what_the_user_gave_up_and_is_still_for_sale_is_seen_in_its_list(tmp_path):
    store = Store.open(tmp_path / "scout.db")
    listing = store.listings.save(FULL, START, whole_page=True).listing
    store.decisions.save(listing.property_id, Decision(choice=Choice.GIVEN_UP, decided_at=START))
    store.listings.withdraw([listing.id], LATER)
    store.listings.still_online([listing.id], LATER + timedelta(days=1))
    assert store.listings.get(listing.id).withdrawn_at is None


def test_a_new_address_does_not_put_a_closed_listing_back_on_sale(listings):
    listing = listings.save(FULL, START, whole_page=True).listing
    listings.close(listing.id, LATER)
    moved = replace(BARE, url="https://exemple.example/ailleurs/A1")
    after = listings.save(moved, LATER + timedelta(days=1)).listing
    assert (after.url, after.withdrawn_at) == (moved.url, LATER)
    listings.still_online([listing.id], LATER + timedelta(days=8))
    assert listings.get(listing.id).withdrawn_at is None


def test_a_page_that_says_for_sale_again_settles_it(listings):
    listing = listings.save(FULL, START, whole_page=True).listing
    listings.close(listing.id, LATER)
    listings.save(FULL, LATER, whole_page=True)
    listings.withdraw([listing.id], LATER)
    listings.still_online([listing.id], LATER + timedelta(hours=2))
    assert listings.get(listing.id).withdrawn_at is None


def test_news_are_opened_before_what_was_already_online(listings):
    def add(name: str, moment, **options) -> None:
        listings.save(replace(BARE, external_id=name), moment, **options)

    add("stock", LATER, starting_stock=True)
    add("old news", START)
    add("news", LATER)
    add("read", LATER, whole_page=True)
    add("withdrawn", LATER)
    listings.withdraw([listings.find("exemple", "withdrawn").id], LATER)
    assert [listing.external_id for listing in listings.unopened("exemple")] == [
        "news",
        "old news",
        "stock",
    ]


def test_online_listings_come_in_batches(listings):
    ids = [listings.save(replace(BARE, external_id=str(n)), START).listing.id for n in range(5)]
    listings.withdraw([ids[1]], LATER)
    first = listings.online(limit=3)
    assert [listing.id for listing in first] == [ids[0], ids[2], ids[3]]
    assert [listing.id for listing in listings.online(after=first[-1].id, limit=3)] == [ids[4]]
