from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from scout.core.criteria import Between, Commune, Communes, Criterion, Level, OneOf, Search
from scout.core.decision import Choice, Decision
from scout.core.errors import StoreError
from scout.core.listing import Channel, Fact, Facts, Kind, ListingDraft, Origin, PricePoint
from scout.core.privacy import REMOVED
from scout.core.state import RunOutcome, RunReport
from scout.core.verdict import Outcome, Verdict
from scout.store import Store
from scout.store.database import Database
from scout.store.listings import Known, Listings
from tests.fakes import START, worked_daily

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


@pytest.mark.parametrize(
    ("before", "after", "kept"),
    [
        ((47.22, -1.55), (47.23, -1.53), (47.22, -1.55)),  # hidden, and drawn again
        ((47.20, -1.55), (47.24, -1.55), (47.20, -1.55)),  # as far as they were seen to go
        ((47.20, -1.55), (47.25, -1.55), (47.25, -1.55)),  # too far: the agency corrected it
        ((47.2184, -1.5536), (47.2231, -1.5411), (47.2231, -1.5411)),  # neither is hidden
        ((47.22, -1.55), (47.2231, -1.5411), (47.2231, -1.5411)),  # nor is it any longer
        ((47.2184, -1.5536), (47.22, -1.54), (47.22, -1.54)),
        ((47.22, -1.55), None, None),
        (None, (47.22, -1.55), (47.22, -1.55)),
    ],
)
def test_a_home_whose_site_hides_it_stays_where_it_was(listings, before, after, kept):
    """Drawn again at each visit, it would come in and out of the area searched."""

    def at(spot: tuple[float, float] | None) -> ListingDraft:
        said = {"price": 350_000} | dict(zip(("latitude", "longitude"), spot or (), strict=False))
        return replace(BARE, facts=tuple(Fact(name, value, FIELD) for name, value in said.items()))

    listings.save(at(before), START, whole_page=True)
    known = listings.save(at(after), LATER, whole_page=True).listing.known
    assert (known.latitude, known.longitude) == (kept or (None, None))


def test_a_page_is_believed_against_the_place_that_a_list_gives(listings):
    def at(latitude: float, origin: Origin) -> ListingDraft:
        spot = {"latitude": latitude, "longitude": -1.55}
        return replace(BARE, facts=tuple(Fact(n, value, origin) for n, value in spot.items()))

    listings.save(at(47.22, ADDRESS), START)
    page = listings.save(at(47.23, FIELD), LATER, whole_page=True).listing
    assert page.known.latitude == 47.23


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


def test_a_different_title_is_another_text(listings, mark):
    """What Claude quotes may come from it."""
    listing = listings.save(FULL, START).listing
    mark("read_at", listing.id)
    after = listings.save(replace(BARE, title="Maison sans jardin"), LATER).listing
    assert after.read_at is None
    assert TEXT not in {fact.origin for fact in after.facts}
    assert WORDS in {fact.origin for fact in after.facts}, "its description still says it"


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


GARDEN_FIELD = Fact("garden", True, FIELD)
GARDEN_READ = Fact("garden", True, TEXT, "jardin clos")
PRICE_FIELD = Fact("price", 300_000, FIELD)
FIVE_ROOMS, THREE_ROOMS = Fact("rooms", 5, FIELD), Fact("rooms", 3, FIELD)
BEDROOMS = Fact("bedrooms", 3, FIELD)
ROOMS_READ = Fact("rooms", 5, TEXT, "5 pièces")
HOUSE, PLOT = Fact("kind", Kind.HOUSE, FIELD), Fact("land_area", 433, FIELD)
AS_THE_PLOT, SMALLER = Fact("garden_area", 433, FIELD), Fact("garden_area", 330, FIELD)


@pytest.mark.parametrize(
    ("before", "after", "stays_read"),
    [
        ([GARDEN_FIELD, PRICE_FIELD], [PRICE_FIELD], False),  # nobody says it any more
        ([GARDEN_FIELD, PRICE_FIELD], [replace(GARDEN_FIELD, value=False), PRICE_FIELD], True),
        ([GARDEN_FIELD, PRICE_FIELD, GARDEN_READ], [PRICE_FIELD], True),  # Claude did
        ([PRICE_FIELD, Fact("photo_count", 4, FIELD)], [PRICE_FIELD], True),  # no text tells it
        # As many rooms as bedrooms: the count of the rooms is not believed any more.
        ([FIVE_ROOMS, BEDROOMS], [THREE_ROOMS, BEDROOMS], False),
        ([FIVE_ROOMS, BEDROOMS, ROOMS_READ], [THREE_ROOMS, BEDROOMS], True),
        ([THREE_ROOMS, BEDROOMS], [THREE_ROOMS, BEDROOMS], True),  # it never was
        # A garden as large as the plot of a house only says that there is one.
        ([HOUSE, PLOT, AS_THE_PLOT], [HOUSE, PLOT, SMALLER], True),
        ([HOUSE, PLOT, AS_THE_PLOT], [HOUSE, PLOT], False),
    ],
)
def test_what_a_field_no_longer_says_is_to_be_read(listings, mark, before, after, stays_read):
    """Claude was told not to look for it. The home would be discarded for a lost field."""
    page = replace(BARE, description="Maison avec jardin clos.")
    listing = listings.save(replace(page, facts=tuple(before)), START, whole_page=True).listing
    mark("read_at", listing.id)
    listings.not_read([listing.id] * 3)
    saved = listings.save(replace(page, facts=tuple(after)), LATER, whole_page=True).listing
    assert (saved.read_at is not None) is stays_read


def test_what_the_list_says_takes_nothing_away_from_the_page(listings, mark):
    """It gives a plot as large as the garden, which the page leaves out: Claude would read the
    same text again each time that the one or the other is seen."""
    page = replace(BARE, description="Maison avec jardin clos.", facts=(HOUSE, AS_THE_PLOT))
    listing = listings.save(page, START, whole_page=True).listing
    mark("read_at", listing.id)
    listed = replace(BARE, facts=(replace(PLOT, origin=ADDRESS),))
    after = listings.save(listed, LATER).listing
    assert after.known.garden_area is None
    assert after.read_at is not None


def test_a_page_that_comes_with_its_reading_needs_no_other(listings, mark):
    page = replace(BARE, description="Maison avec jardin clos.")
    listing = listings.save(replace(page, facts=(GARDEN_FIELD,)), START, whole_page=True).listing
    mark("read_at", listing.id)
    read = Fact("condition", "good", TEXT, "Maison")
    draft = replace(page, facts=(PRICE_FIELD, read))
    assert listings.save(draft, LATER, whole_page=True).listing.read_at is not None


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


def test_a_price_that_changes_in_the_list_counts_until_the_page_is_read_again(listings):
    listings.save(priced(350_000, ADDRESS), START)
    listings.save(priced(345_000), START, whole_page=True)
    same = listings.save(priced(350_000, ADDRESS), LATER).listing
    assert same.known.price == 345_000
    lower = listings.save(priced(330_000, ADDRESS), LATER).listing
    assert (lower.known.price, lower.prices[-1].price) == (330_000, 330_000)
    read = listings.save(priced(328_000), LATER, whole_page=True).listing
    assert (read.known.price, listings.known("exemple")["A1"].listed_price) == (328_000, 330_000)


@pytest.mark.parametrize(
    "way",
    [
        "https://www.agence.example/annonces/A1",
        "http://agence.example/annonces/A1/",
        "https://AGENCE.example/annonces/A1",
    ],
)
def test_a_listing_is_found_by_its_address_however_it_is_written(listings, way):
    saved = listings.save(FULL, START).listing
    assert listings.at(way) == [saved]


@pytest.mark.parametrize(
    "way",
    [
        "https://agence.example/annonces/a1",  # for some sites, another page
        "https://agence.example/annonces/A1?bien=2",
        "https://agence.example/annonces/A1#/bien/2",
        "https://autre.example/annonces/A1",
        "https://[agence.example/annonces/A1",
        "",
    ],
)
def test_another_address_leads_to_no_listing(listings, way):
    listings.save(FULL, START)
    listings.save(BARE, START)  # without any address
    assert listings.at(way) == []


def test_a_site_may_tell_its_pages_apart_by_what_follows_the_sign(listings):
    one, two = (
        listings.save(
            replace(FULL, external_id=name, url=f"https://agence.example/#/bien/{name}"), START
        ).listing
        for name in ("12", "34")
    )
    assert listings.at("http://www.agence.example/#/bien/12") == [one]
    assert listings.at("https://agence.example/#/bien/34") == [two]


def test_of_two_listings_at_the_same_address_the_one_online_comes_first(listings):
    new = listings.save(replace(FULL, external_id="A2"), START).listing
    old = listings.save(FULL, START, whole_page=True).listing
    found = [one.id for one in listings.at(FULL.url)]
    assert found == [old.id, new.id], "the first one says the most"
    listings.withdraw([old.id], LATER)
    assert [one.id for one in listings.at(FULL.url)] == [new.id, old.id]


def sent_from(address: str, name: str) -> ListingDraft:
    return replace(FULL, external_id=name, url=address, channel=Channel.EXTENSION)


def test_a_page_sent_before_its_site_was_read_takes_its_name_there(listings):
    """The home would be shown twice, and the user has sorted it already."""
    sent = listings.save(sent_from("https://www.agence.example/annonces/A1/", "/a"), START)
    listed = listings.save(replace(BARE, url=FULL.url), LATER)
    assert (listed.is_new, listed.listing.id) == (False, sent.listing.id)
    assert (listed.listing.external_id, listed.listing.channel) == (BARE.external_id, Channel.SITE)
    assert listed.listing.first_seen_at == START
    assert listed.listing.title == FULL.title
    assert listings.find(FULL.source, "/a") is None


@pytest.mark.parametrize(
    "names, source",
    [
        (["/a", "b2"], FULL.source),  # the site has a single address for all of its homes
        (["/a"], "autre"),
    ],
)
def test_no_other_listing_takes_the_name_of_a_page(listings, names, source):
    for name in names:
        listings.save(sent_from(FULL.url, name), START)
    listed = listings.save(replace(BARE, url=FULL.url, source=source), LATER)
    assert listed.is_new
    assert [one.external_id for one in listings.at(FULL.url)][: len(names)] == names


def test_two_listings_of_a_site_never_become_one(listings):
    listings.save(FULL, START)
    assert listings.save(replace(FULL, external_id="A2"), START).is_new


def test_the_listings_of_a_site_are_found_by_their_price_now(listings):
    def add(name, price, source="exemple", moment=START):
        facts = (Fact("price", price, FIELD),)
        draft = replace(BARE, source=source, external_id=name, facts=facts)
        return listings.save(draft, moment).listing

    first, sold = add("A1", 300_000), add("A2", 300_000)
    add("A3", 1_300_000)
    add("A1", 300_000, "autre")
    listings.close(sold.id, START)
    assert [one.id for one in listings.at_the_price("exemple", 300_000)] == [first.id]
    add("A1", 280_000, moment=LATER)
    assert listings.at_the_price("exemple", 300_000) == []
    assert [one.id for one in listings.at_the_price("exemple", 280_000)] == [first.id]


def test_a_listing_may_change_its_name_and_nothing_else(listings):
    known = listings.save(FULL, START).listing
    listings.rename(known.id, "B7")
    assert listings.find("exemple", "A1") is None
    assert listings.find("exemple", "B7") == replace(known, external_id="B7")


@pytest.mark.parametrize(
    "first, opened, then, whole, kept",
    [
        (Channel.MAIL, False, Channel.EXTENSION, True, Channel.EXTENSION),
        (Channel.EXTENSION, True, Channel.MAIL, False, Channel.EXTENSION),
        (Channel.EXTENSION, True, Channel.SITE, False, Channel.SITE),
        (Channel.MAIL, False, Channel.MAIL, False, Channel.MAIL),
        (Channel.PASTE, True, Channel.EXTENSION, True, Channel.EXTENSION),
    ],
)
def test_a_listing_comes_by_whoever_says_the_most_of_it(listings, first, opened, then, whole, kept):
    listings.save(replace(FULL, channel=first), START, whole_page=opened)
    saved = listings.save(replace(BARE, channel=then), LATER, whole_page=whole).listing
    assert (saved.channel, saved.url) == (kept, FULL.url)


def test_scout_opens_what_a_site_lists_and_nothing_else(store):
    """The same site may have sent an alert, and the user one of its pages."""
    listings = store.listings
    for number, channel in enumerate(Channel):
        for opened in (False, True):
            draft = replace(FULL, external_id=f"{channel}-{opened}", channel=channel)
            saved = listings.save(draft, START + timedelta(minutes=number), whole_page=opened)
            decision = Decision(choice=Choice.TO_CONTACT, decided_at=START)
            store.decisions.save(saved.listing.property_id, decision)
    much_later = START + timedelta(days=9)
    asked = [
        *listings.unopened("exemple"),
        *listings.to_follow("exemple", much_later),
        *listings.last_read("exemple", 9),
    ]
    assert [one.external_id for one in asked] == ["site-False", "site-True", "site-True"]


def test_a_survey_knows_what_the_user_sent(listings):
    for channel in Channel:
        listings.save(replace(FULL, external_id=channel, channel=channel), START)
    assert {name: one.channel for name, one in listings.known("exemple").items()} == {
        channel: channel for channel in Channel
    }


def test_a_survey_compares_with_everything_the_source_gave(listings):
    kept = listings.save(FULL, START).listing
    gone = listings.save(replace(BARE, external_id="B2"), START).listing
    listings.save(replace(BARE, source="autre"), START)
    listings.withdraw([gone.id], LATER)
    assert listings.known("exemple") == {
        "A1": Known(kept.id, FULL.url, online=True, last_seen_at=START),
        "B2": Known(gone.id, None, online=False, last_seen_at=START),
    }


def test_listings_online_are_counted_by_source(listings):
    for source, name in (("safti", "A1"), ("safti", "A2"), ("orpi", "A1")):
        listings.save(replace(BARE, source=source, external_id=name), START)
    listings.withdraw([listings.find("safti", "A2").id], LATER)
    assert listings.online_by_source() == {"orpi": 1, "safti": 1}


def test_the_last_ones_read_are_online_and_told_something(listings):
    """One shown as it is was opened too, but its page said nothing."""

    def opened(name: str, hours: int, draft: ListingDraft = FULL) -> int:
        now = START + timedelta(hours=hours)
        return listings.save(replace(draft, external_id=name), now, whole_page=True).listing.id

    listings.save(replace(FULL, external_id="never opened"), START)
    opened("read", 1), opened("read after", 2), opened("said nothing", 3, BARE)
    listings.close(opened("sold", 4), LATER)
    listings.silent(opened("silent since", 5), LATER)
    listings.lost(opened("nowhere since", 5), START + timedelta(hours=7))
    opened("elsewhere", 6, replace(FULL, source="ailleurs"))
    assert [one.external_id for one in listings.last_read("exemple", 9)] == ["read after", "read"]
    assert [one.external_id for one in listings.last_read("exemple", 1)] == ["read after"]


def test_a_listing_that_nobody_has_seen_for_a_month_is_out_of_sight(store):
    """Its site is turned off, refuses Scout, or is no longer one of those that it reads."""
    listings = store.listings

    def withdrawn_at(name):
        return listings.find("safti", name).withdrawn_at

    def days(number):
        return START + timedelta(days=number)

    worked_daily(store, days(40), days=40)
    for name in ("seen", "lost"):
        listings.save(replace(BARE, source="safti", external_id=name), START)
    listings.still_online([listings.find("safti", "seen").id], days(20))
    listings.lose_sight(days(30))
    assert withdrawn_at("lost") is None
    for day in (31, 40):  # it keeps the first date
        listings.lose_sight(days(day))
        assert (withdrawn_at("seen"), withdrawn_at("lost")) == (None, days(31))
    listings.still_online([listings.find("safti", "lost").id], days(41))
    assert withdrawn_at("lost") is None


def test_back_from_a_month_away_nothing_is_lost_of_sight(store):
    """Nobody was there to ask. Sites have a week of work to answer, whatever its dates."""
    listing = store.listings.save(replace(BARE, source="safti"), START).listing
    back = START + timedelta(days=31)
    worked_daily(store, START, days=9)
    store.runs.start("sites", back)
    for day in range(7):
        store.listings.lose_sight(back + timedelta(days=2 * day))
        assert store.listings.get(listing.id).withdrawn_at is None
        failed = store.runs.start("sites", back + timedelta(days=2 * day + 1))
        store.runs.finish(failed, RunOutcome.FAILED, RunReport(), back)
        worked_daily(store, back + timedelta(days=2 * day), days=1)
    store.listings.lose_sight(back + timedelta(days=12))
    assert store.listings.get(listing.id).withdrawn_at == back + timedelta(days=12)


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


def test_a_page_that_leads_nowhere_is_to_be_asked_for_again_the_day_after(store):
    listings, day = store.listings, timedelta(days=1)
    new = listings.save(replace(FULL, external_id="new"), START).listing
    read = listings.save(replace(FULL, external_id="read"), START, whole_page=True).listing
    store.decisions.save(read.property_id, Decision(choice=Choice.TO_CONTACT, decided_at=START))

    def to_open(now):
        """Their site still lists them."""
        listings.still_online([new.id, read.id], now)
        found = [*listings.unopened("exemple"), *listings.to_follow("exemple", now - day)]
        return [one.external_id for one in found]

    first = START + 2 * day
    assert to_open(first) == ["new", "read"]
    for one in (new, read):
        listings.lost(one.id, first)
    assert to_open(first + timedelta(hours=23)) == []
    assert listings.get(new.id).withdrawn_at == first, "nobody has seen that it is for sale"
    assert (listings.get(read.id).withdrawn_at, listings.get(read.id).facts) == (None, read.facts)
    second = first + day + timedelta(minutes=1)
    assert to_open(second) == ["new", "read"]
    for one in (new, read):
        listings.lost(one.id, second)
        assert listings.get(one.id).withdrawn_at == second
    assert to_open(second + 6 * day) == []
    assert to_open(second + 8 * day) == ["read"], "it was for sale once: like a page that says sold"
    assert sorted(to_open(second + 31 * day)) == ["new", "read"]
    listings.lost(new.id, second + 31 * day)
    assert to_open(second + 33 * day) == ["read"], "for good at once: it never showed anything"


@pytest.mark.parametrize("said", ["the page", "sold"])
def test_a_page_that_speaks_of_its_home_again_is_not_lost_any_more(listings, said):
    day = timedelta(days=1)
    listing = listings.save(FULL, START, whole_page=True).listing
    listings.lost(listing.id, START + day)
    if said == "sold":
        listings.close(listing.id, START + 2 * day)
        listings.for_sale_again(listing.id, START + 3 * day)
    else:
        listings.save(FULL, START + 2 * day, whole_page=True)
    listings.lost(listing.id, START + 4 * day)
    assert listings.get(listing.id).withdrawn_at is None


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


@pytest.mark.parametrize("channel", [Channel.MAIL, Channel.EXTENSION, Channel.PASTE])
def test_what_scout_never_opens_comes_back_with_all_that_it_said(listings, channel):
    """A sale fell through, and an alert tells of the home again. Scout opens no page of a big
    site: to be opened again would mean to lose what the user sent of it."""
    listing = listings.save(replace(FULL, channel=channel), START, whole_page=True).listing
    listings.close(listing.id, LATER)
    listings.still_online([listing.id], LATER + timedelta(days=6))
    assert listings.get(listing.id).withdrawn_at == LATER
    listings.still_online([listing.id], LATER + timedelta(days=8))
    back = listings.get(listing.id)
    assert (back.withdrawn_at, back.closed_at) == (None, None)
    assert (back.opened_at, back.facts) == (listing.opened_at, listing.facts)


def test_what_scout_never_opened_and_may_not_open_is_not_left_alone_for_a_month(listings):
    """The home of an alert, said sold by the next one: nothing says that it was never for sale."""
    listing = listings.save(replace(FULL, channel=Channel.MAIL), START).listing
    assert listing.opened_at is None
    listings.close(listing.id, LATER)
    listings.still_online([listing.id], LATER + timedelta(days=8))
    assert listings.get(listing.id).withdrawn_at is None


def test_a_home_shown_for_sale_after_it_was_said_sold_is_for_sale_again(listings):
    listing = listings.save(FULL, START, whole_page=True).listing
    listings.close(listing.id, LATER)
    listings.for_sale_again(listing.id, LATER - timedelta(minutes=1))  # it was, before that
    assert listings.get(listing.id).withdrawn_at == LATER
    listings.for_sale_again(listing.id, LATER + timedelta(minutes=1))
    back = listings.get(listing.id)
    assert (back.withdrawn_at, back.closed_at) == (None, None)
    assert back.opened_at == listing.opened_at
    listings.still_online([listing.id], LATER + timedelta(hours=1))
    assert listings.get(listing.id).withdrawn_at is None


def test_a_home_shown_for_sale_that_nobody_said_sold_stays_as_it_is(listings):
    gone, online = (
        listings.save(replace(FULL, external_id=name), START, whole_page=True).listing
        for name in ("A1", "A2")
    )
    listings.withdraw([gone.id], LATER)
    for listing in (gone, online):
        before = listings.get(listing.id)
        listings.for_sale_again(listing.id, LATER + timedelta(days=1))
        assert listings.get(listing.id) == before


def test_a_home_sold_since_the_first_look_is_left_alone_for_a_month(listings):
    """Some sites leave what they sold in their list for years."""
    listing = listings.save(FULL, START).listing
    listings.close(listing.id, START)
    listings.still_online([listing.id], START + timedelta(days=29))
    assert listings.get(listing.id).withdrawn_at == START
    back = START + timedelta(days=31)
    listings.still_online([listing.id], back)
    assert [one.id for one in listings.unopened("exemple")] == [listing.id]
    listings.close(listing.id, back)  # sold again, the second time
    listings.still_online([listing.id], back + timedelta(days=29))
    assert listings.unopened("exemple") == []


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


# --- Read by Claude --------------------------------------------------------------


SEARCH = Search(
    name="Maison",
    criteria=(
        Criterion("kind", Level.REQUIRED, OneOf(frozenset({"house"}))),
        Criterion("cities", Level.REQUIRED, Communes((Commune("44109", "Nantes", "44000"),))),
        Criterion("price", Level.REQUIRED, Between(maximum=350_000)),
    ),
)


@pytest.fixture
def store(path) -> Store:
    return Store.open(path)


@pytest.fixture
def add(store):
    """An opened listing with a description, and what an active search concludes about it."""
    names = iter("ABCDEFGHIJ")
    search = store.searches.save(SEARCH, START).id

    def write(outcome: Outcome | None = Outcome.KEPT, moment=START, stock=False, **changes):
        draft = replace(FULL, external_id=next(names), facts=(), **changes)
        listing = store.listings.save(draft, moment, starting_stock=stock, whole_page=True).listing
        if outcome:
            store.matches.save(search, {listing.property_id: Verdict(outcome, ())}, moment)
        return listing

    return write


def unread(store: Store) -> list[str]:
    return [listing.external_id for listing in store.listings.unread(100)]


def test_claude_reads_what_may_interest_the_user_the_news_first(store, add):
    stock = add(stock=True)
    old, recent = add(), add(Outcome.TO_CHECK, LATER)
    for outcome in (Outcome.DISCARDED, None):
        add(outcome)
    add(description="")
    withdrawn = add()
    store.listings.withdraw([withdrawn.id], LATER)
    bare = replace(FULL, external_id="never opened")
    store.listings.save(bare, LATER)
    assert unread(store) == [one.external_id for one in (recent, old, stock)]
    assert len(store.listings.unread(2)) == 2


@pytest.mark.parametrize(
    ("changes", "is_read"),
    [({}, True), ({"description": ""}, False), ({"channel": Channel.SITE}, False)],
)
def test_claude_reads_the_sentences_of_an_alert(store, add, changes, is_read):
    """Scout never opens its page: nothing more is to be waited for."""
    alert = replace(FULL, external_id="alert", channel=Channel.MAIL, facts=())
    home = store.listings.save(replace(alert, **changes), START).listing.property_id
    search = store.searches.all()[0].id
    store.matches.save(search, {home: Verdict(Outcome.TO_CHECK, ())}, START)
    assert unread(store) == ["alert"] * is_read


@pytest.mark.parametrize("choice", list(Choice))
def test_the_choice_of_the_user_comes_before_the_one_of_the_search(store, add, choice):
    kept, discarded = add(), add(Outcome.DISCARDED)
    for one in (kept, discarded):
        store.decisions.save(one.property_id, Decision(choice=choice, decided_at=LATER))
    wanted = choice not in (Choice.DISCARDED, Choice.GIVEN_UP)
    assert set(unread(store)) == ({kept.external_id, discarded.external_id} if wanted else set())


def test_nothing_is_read_for_a_search_put_aside(store, add):
    add()
    (search,) = store.searches.all()
    store.searches.save(replace(search, active=False), LATER)
    assert unread(store) == []


def test_a_second_reading_completes_the_first(store, add):
    """It is asked for what the page no longer says: the rest was found in the same text."""
    listing = add()
    good, garden = Fact("condition", "good", TEXT, "bon"), Fact("garden", True, TEXT, "jardin")
    assert store.listings.read(listing, [good, garden], LATER).facts == (good, garden)
    large = Fact("garden", True, TEXT, "grand jardin")
    after = store.listings.read(listing, [large], LATER)
    assert (after.facts, after.read_at) == ((good, large), LATER)
    assert unread(store) == []
    assert store.listings.read_since(LATER) == 1
    assert store.listings.read_since(LATER + timedelta(seconds=1)) == 0


def test_a_reading_with_nothing_in_it_is_not_asked_for_again(store, add):
    assert store.listings.read(add(), (), LATER).read_at == LATER
    assert unread(store) == []


@pytest.mark.parametrize("change", [{"description": "Maison refaite."}, {"title": "Villa"}])
def test_a_reading_of_an_older_text_is_not_kept(store, add, change):
    """The site changed the page while Claude was reading."""
    listing = add()
    store.listings.save(replace(BARE, external_id=listing.external_id, **change), LATER)
    assert store.listings.read(listing, (Fact("garden", True, TEXT, "jardin"),), LATER) is None
    assert unread(store) == [listing.external_id]
    assert store.listings.get(listing.id).facts == ()


def test_no_way_to_reach_someone_comes_back_with_a_quote(store, add):
    quote = "jardin, appelez le 06 12 34 56 78"
    after = store.listings.read(add(), (Fact("garden", True, TEXT, quote),), LATER)
    assert after.facts[0].quote == f"jardin, appelez le {REMOVED}"


def test_a_listing_without_an_answer_does_not_hold_the_others_up(store, add):
    stock, recent = add(stock=True), add(moment=LATER)
    store.listings.not_read([recent.id])
    assert unread(store) == [stock.external_id, recent.external_id]


def test_a_listing_that_claude_cannot_read_is_left_alone(store, add):
    listing, other = add(), add()
    for _ in range(3):
        assert listing.external_id in unread(store)
        store.listings.not_read([listing.id])
    assert unread(store) == [other.external_id]
    draft = replace(BARE, external_id=listing.external_id, description="Un autre texte.")
    store.listings.save(draft, LATER)
    assert listing.external_id in unread(store), "another text, another chance"


def test_a_field_lost_while_claude_was_reading_is_still_looked_for(store, add):
    """It was told not to: the page said it, when the question was asked."""
    page = replace(FULL, external_id=add().external_id, facts=(GARDEN_FIELD, PRICE_FIELD))
    shown = store.listings.save(page, START, whole_page=True).listing
    store.listings.save(replace(page, facts=(PRICE_FIELD,)), START, whole_page=True)
    good = Fact("condition", "good", TEXT, "bon")
    kept = store.listings.read(shown, [good], LATER)
    assert good in kept.facts
    assert unread(store) == [shown.external_id]
    assert store.listings.read(kept, [], LATER).read_at == LATER, "once is enough"
    store.listings.save(page, START, whole_page=True)
    store.listings.save(replace(page, facts=(PRICE_FIELD,)), LATER, whole_page=True)
    assert store.listings.read(shown, [GARDEN_READ], LATER).read_at == LATER, "Claude said it"


def test_a_reading_that_belies_a_field_is_followed_by_another(store, add):
    """« 3 pièces » in a field, « 3 chambres » in the text: Claude was told to leave the rooms."""
    page = replace(FULL, external_id=add().external_id, facts=(THREE_ROOMS, PRICE_FIELD))
    shown = store.listings.save(page, START, whole_page=True).listing
    found = Fact("bedrooms", 3, TEXT, "3 chambres")
    assert store.listings.read(shown, [found], LATER).read_at is None
    again = store.listings.get(shown.id)
    assert unread(store) == [shown.external_id]
    assert store.listings.read(again, [found, ROOMS_READ], LATER).read_at == LATER
    assert store.listings.get(shown.id).known.rooms == 5
    assert store.listings.read(again, [found], LATER).read_at == LATER, "once is enough"


def test_a_page_that_loses_a_field_gets_another_chance_too(store, add):
    listing = add()
    page = replace(FULL, external_id=listing.external_id, facts=(GARDEN_FIELD, PRICE_FIELD))
    store.listings.save(page, START, whole_page=True)
    store.listings.not_read([listing.id] * 3)
    assert unread(store) == []
    store.listings.save(replace(page, facts=(PRICE_FIELD,)), LATER, whole_page=True)
    assert unread(store) == [listing.external_id]
