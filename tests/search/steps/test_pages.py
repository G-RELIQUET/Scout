"""The pages worth opening, in their order, and what becomes of what they say."""

import logging
from dataclasses import replace

import pytest

from scout.core.criteria import Between, Communes, Criterion, Level
from scout.core.decision import Choice, Decision
from scout.core.errors import (
    DailyLimitError,
    NoHomeError,
    PageClosedError,
    PageGoneError,
    SiteBrokenError,
    SiteChangedError,
    SiteRefusedError,
    SiteUnreachableError,
    SoldError,
    StoreError,
)
from scout.core.listing import Channel, Origin, PricePoint
from scout.core.state import RunReport, SourceStatus
from scout.core.verdict import Outcome
from scout.search.steps import judge_property
from tests.fakes import START
from tests.search.steps.world import AT_LEAST_FOUR_ROOMS, DAY, HOUR, NANTES_AND_REZE, REZE, Site

CLOSED = PageClosedError("Page fermée aux programmes.")
GONE = PageGoneError("Cette page n'existe plus.")
SOLD = SoldError("Ce bien est vendu.")
GARAGE = NoHomeError("Ce n'est pas un logement.")
BROKEN = SiteBrokenError("Ce site ne répond pas.")
SILENT = SiteUnreachableError("Ce site ne répond pas.")
UNREADABLE = SiteChangedError("Cette page est illisible.")


# --- Which pages, and in which order --------------------------------------------


def test_news_come_first_then_in_turn_what_is_followed_and_the_starting_stock(world, site):
    site.sell("A1", "A2", "A3", "A4")
    world.limit = 2
    world.collect()
    assert world.asked == ["A4", "A3"]
    world.limit = 300
    site.sell("B1", "B2")
    world.collect(after=DAY + HOUR)
    assert world.asked == ["B2", "B1", "A3", "A2", "A4", "A1"]


def test_a_page_that_every_search_discards_from_its_address_is_not_opened(world, site):
    world.search(AT_LEAST_FOUR_ROOMS, id=1)
    site.sell("small", kind="house-2")
    site.sell("large", kind="house-5")
    site.sell("unknown")
    world.collect()
    assert world.asked == ["unknown", "large"]
    assert world.outcomes("small") == {1: Outcome.DISCARDED}
    world.search()  # another one, without this criterion
    world.collect(after=HOUR)
    assert world.asked == ["small"]


def test_a_followed_listing_is_read_once_a_day_at_most(world, site):
    site.sell("A1")
    site.sell("dear", price=900_000)
    world.collect()
    site.sell("A1", price=280_000)
    world.collect(after=DAY)
    assert world.asked == []
    world.collect(after=HOUR)
    assert world.asked == ["A1"]  # nobody wants the other one
    later = START + DAY + HOUR
    assert world.listing("A1").prices == (PricePoint(300_000, START), PricePoint(280_000, later))
    world.collect(after=HOUR)
    assert world.asked == []


def test_a_listing_a_little_too_dear_is_read_again_once_a_week(world, site):
    """The search accepts 350 000 €. Nobody would see the price come down otherwise."""
    world.search(AT_LEAST_FOUR_ROOMS, id=1)
    site.sell("near", price=385_000, rooms=5)
    site.sell("too_far", price=390_000, rooms=5)
    site.sell("too_small", price=385_000, rooms=3)
    site.sell("refused", price=385_000, rooms=5)
    world.collect()
    decision = Decision(choice=Choice.DISCARDED, decided_at=START)
    world.store.decisions.save(world.listing("refused").property_id, decision)
    for name in ("near", "too_far", "too_small", "refused"):
        site.adverts[name].states["price"] = 340_000
    world.collect(after=7 * DAY)
    assert world.asked == []
    world.collect(after=HOUR)
    assert world.asked == ["near"]
    assert world.outcomes("near") == {1: Outcome.KEPT}


def test_a_listing_that_a_single_search_looks_at_is_opened(world, site):
    world.search(Criterion("cities", Level.REQUIRED, Communes((REZE,))))
    site.sell("A1", place="reze-44400")
    world.collect()
    assert world.asked == ["A1"]
    assert world.outcomes("A1") == {2: Outcome.KEPT}


def test_a_listing_that_two_searches_want_read_again_is_opened_once(world, site):
    """Too dear for one, and followed for the other."""
    world.search(Criterion("price", Level.REQUIRED, Between(maximum=400_000)))
    site.sell("A1", price=380_000)
    world.collect()
    assert world.outcomes("A1") == {1: Outcome.DISCARDED, 2: Outcome.KEPT}
    world.collect(after=8 * DAY)
    assert world.asked == ["A1"]


def test_a_listing_kept_by_the_user_is_followed_whatever_its_verdict(world, site):
    site.sell("dear", price=900_000)
    world.collect()
    decision = Decision(choice=Choice.TO_CONTACT, decided_at=START)
    world.store.decisions.save(world.listing("dear").property_id, decision)
    world.collect(after=DAY + HOUR)
    assert world.asked == ["dear"]


@pytest.mark.parametrize("whole_page", [False, True])
@pytest.mark.parametrize("channel", [Channel.EXTENSION, Channel.PASTE, Channel.MAIL])
def test_a_listing_sent_by_the_user_is_neither_opened_nor_withdrawn(
    world, site, channel, whole_page
):
    """Its site is one that Scout reads, and doesn't list it."""
    site.sell("B1")
    lead = site.read_address(site.sell("A1").url)
    del site.adverts["A1"]
    world.store.listings.save(replace(lead, channel=channel), START, whole_page=whole_page)
    for _ in range(3):
        world.collect(after=DAY + HOUR)
        assert world.outcomes("A1") == {1: Outcome.TO_CHECK}
    assert set(world.asked) == {"B1"}


@pytest.mark.parametrize("whole_page", [False, True])
def test_a_listing_sent_by_the_user_is_followed_once_its_site_lists_it(world, site, whole_page):
    lead = site.read_address(site.sell("A1").url)
    sent = replace(lead, channel=Channel.EXTENSION)
    saved = world.store.listings.save(sent, START, whole_page=whole_page).listing
    judge_property(world.kit, saved.property_id)
    world.collect(after=DAY + HOUR)
    assert (world.listing("A1").channel, world.asked) == (Channel.SITE, ["A1"])
    site.adverts.clear()
    site.sell("B1")
    for _ in range(3):
        world.collect(after=DAY + HOUR)
    assert "A1" not in world.online()


def test_a_search_changed_during_a_pass_counts_at_once(world, site):
    site.sell("small", kind="house-2")
    site.sell("large", kind="house-5")
    site.sell("first")
    world.on_page = lambda name: world.search(AT_LEAST_FOUR_ROOMS, id=1)
    world.collect()
    assert world.asked == ["first", "large"]


def test_a_listing_that_the_user_discards_during_a_pass_is_not_opened(world, site):
    site.sell("A1", "A2", "A3")

    def decide(name: str) -> None:
        for other, choice in (("A2", Choice.DISCARDED), ("A1", Choice.TO_CONTACT)):
            decision = Decision(choice=choice, decided_at=START)
            world.store.decisions.save(world.listing(other).property_id, decision)

    world.on_page = decide
    world.collect()
    assert world.asked == ["A3", "A1"]


def test_a_search_that_now_looks_elsewhere_ends_the_turn(world, site):
    site.sell("A1", "A2", "A3")
    world.on_page = lambda name: world.search(NANTES_AND_REZE, id=1)
    assert world.collect().errors == ()
    assert world.asked == ["A3"]
    site.sell("B1", place="reze-44400")
    world.collect(after=HOUR)
    assert world.asked == ["B1", "A2", "A1"]


def test_a_site_disabled_during_a_pass_is_left_at_once(world, site):
    site.sell("A1", "A2", "A3")
    world.on_page = lambda name: world.store.sources.enable("exemple", False)
    world.collect()
    assert world.asked == ["A3"]


# --- The daily limit ------------------------------------------------------------


def test_a_fifth_of_the_day_is_kept_for_the_news(world, site):
    world.limit = 20
    site.sell("A1", "A2", "A3")
    world.collect()
    world.search(NANTES_AND_REZE, id=1)
    site.sell(*(f"B{n}" for n in range(14)), place="reze-44400")
    world.collect(after=HOUR)
    assert len(world.asked) == 20 - 3 - 4  # what was already online leaves four pages
    site.sell("C1", "C2", "C3", "C4", "C5")
    report = world.collect(after=HOUR)
    assert world.asked == ["C5", "C4", "C3", "C2"]
    assert (report.errors, world.state().status) == ((), SourceStatus.WORKING)
    world.collect(after=DAY)
    assert (world.asked[0], len(world.asked)) == ("C1", 16)  # what is followed leaves them too


def test_the_limit_of_the_day_is_no_trouble(world, site):
    site.sell("A1", "A2", "A3")
    site.adverts["A2"].at_the_door = DailyLimitError("Assez de pages pour aujourd'hui.")
    assert world.collect() == RunReport(found=3, opened=1)
    assert world.asked == ["A3", "A2"]
    state = world.state()
    assert (state.status, state.problem) == (SourceStatus.WORKING, None)


def test_the_limit_of_the_day_does_not_hide_a_site_that_has_changed(world, site):
    site.sell("A1", "A2", "A3", "A4", "A5", "A6")
    for name in ("A2", "A3", "A4", "A5", "A6"):
        site.adverts[name].in_the_page = UNREADABLE
    world.collect()
    assert world.state().status is SourceStatus.CHANGED
    site.adverts["A1"].at_the_door = DailyLimitError("Assez de pages pour aujourd'hui.")
    world.collect(after=HOUR)
    assert (world.asked, world.state().status) == (["A1"], SourceStatus.CHANGED)


# --- What a page says -----------------------------------------------------------


@pytest.mark.parametrize(
    ("trouble", "outcome"),
    [
        ({}, Outcome.DISCARDED),
        ({"at_the_door": CLOSED}, Outcome.TO_CHECK),
        ({"at_the_door": UNREADABLE}, Outcome.TO_CHECK),
        ({"in_the_page": UNREADABLE}, Outcome.TO_CHECK),
    ],
)
def test_a_page_is_judged_before_the_next_one_is_asked_for(world, site, trouble, outcome):
    site.sell("A1")
    site.adverts["dear"] = replace(site.sell("dear", price=900_000), **trouble)
    shown = []
    world.on_page = lambda name: name == "A1" and shown.append(world.outcomes("dear"))
    world.collect()
    assert shown == [{1: outcome}]


def test_a_page_read_again_replaces_what_it_said_before(world, site):
    site.sell("A1", kind="house-5", pool=True)
    world.collect()
    site.sell("A1", kind="house-5", lift=False)
    world.collect(after=DAY + HOUR)
    known = world.listing("A1").known
    assert (known.pool, known.lift, known.rooms) == (None, False, 5)


def test_a_listing_keeps_the_address_of_the_list(world, site):
    """Its page has another one, that the next survey would take for a move."""
    address = site.sell("A1").url
    site.read_page = lambda page: replace(Site.read_page(site, page), url=f"{address}/vente")
    world.collect()
    assert world.listing("A1").url == address


# --- Pages that say nothing -----------------------------------------------------


@pytest.mark.parametrize(
    "trouble", [{"at_the_door": GONE}, {"in_the_page": GONE}, {"leads_to": "A1"}]
)
def test_a_page_that_is_gone_withdraws_its_listing(world, site, trouble):
    """The site still has it in its list. It is believed the second time, the day after."""
    site.sell("A1", price=250_000)
    site.adverts["A2"] = replace(site.sell("A2"), **trouble)
    assert world.collect().errors == ()
    assert world.online() == {"A1"}
    assert world.listing("A2").known.price is None
    assert world.listing("A1").known.price == 250_000
    world.collect(after=HOUR)
    assert (world.online(), world.asked) == ({"A1"}, [])
    world.collect(after=DAY)
    assert (world.online(), world.asked) == ({"A1"}, ["A1", "A2"])
    world.collect(after=DAY + HOUR)
    assert world.asked == ["A1"]


@pytest.mark.parametrize(
    "trouble", [{"at_the_door": GONE}, {"in_the_page": GONE}, {"leads_to": "A1"}]
)
def test_a_page_that_leads_elsewhere_for_a_moment_hides_nothing(world, site, trouble):
    """Seen on a real network: two homes in four were still for sale."""
    site.sell("A1", "A2")
    world.collect()
    new = site.sell("A3")
    for name in ("A2", "A3"):
        site.adverts[name] = replace(site.adverts[name], **trouble)
    assert world.collect(after=DAY + HOUR).errors == ()
    assert world.asked == ["A3", "A1", "A2"]
    assert world.online() == {"A1", "A2"}, "the one that was read stays as it was"
    assert world.listing("A2").known.price == 300_000
    site.adverts |= {"A2": replace(new, url=site.adverts["A2"].url), "A3": new}
    world.collect(after=HOUR)
    assert world.asked == [], "once a day, like the others"
    world.collect(after=DAY)
    assert (world.online(), {*world.asked}) == ({"A1", "A2", "A3"}, {"A1", "A2", "A3"})
    site.adverts["A2"] = replace(site.adverts["A2"], **trouble)
    world.collect(after=DAY + HOUR)
    assert world.online() == {"A1", "A2", "A3"}, "it was read since: the count starts again"


def test_nobody_hears_of_a_new_home_whose_page_leads_nowhere(world, site):
    """The list alone says that it is for sale: it is judged, then told, once its page is read."""
    site.sell("A1")
    world.collect()
    good = site.sell("A2")
    site.adverts["A2"] = replace(good, at_the_door=GONE)
    world.collect(after=DAY + HOUR)
    assert (world.asked, world.online()) == (["A2", "A1"], {"A1"})
    assert world.outcomes("A2") == {}
    site.adverts["A2"] = good
    world.collect(after=DAY + HOUR)
    assert world.outcomes("A2") == {1: Outcome.KEPT}


@pytest.mark.parametrize("choice", [None, Choice.TO_CONTACT])
def test_what_was_said_sold_does_not_come_back_with_a_page_that_leads_nowhere(world, site, choice):
    """The list of the site still has it, a week later. Its page was only taken away."""
    site.sell("A1", "A2")
    world.collect()
    if choice:
        decision = Decision(choice=choice, decided_at=START)
        world.store.decisions.save(world.listing("A2").property_id, decision)
    good = site.adverts["A2"]
    site.adverts["A2"] = replace(good, in_the_page=SOLD)
    world.collect(after=DAY + HOUR)
    assert world.online() == {"A1"}
    site.adverts["A2"] = replace(good, at_the_door=GONE)
    asked = []
    for _ in range(20):
        world.collect(after=DAY + HOUR)
        assert world.online() == {"A1"}
        asked += [name for name in world.asked if name == "A2"]
    assert len(asked) == 2, "after a week, then the day after, then not for a month"


def test_a_page_that_said_sold_was_there_so_the_count_starts_again(world, site):
    """Lost for a moment, under offer the day after, then for sale: a second moment, much later,
    must not hide it for a month."""
    site.sell("A1", "A2")
    world.collect()
    good = site.adverts["A2"]
    for trouble in ({"at_the_door": GONE}, {"in_the_page": SOLD}):
        site.adverts["A2"] = replace(good, **trouble)
        world.collect(after=DAY + HOUR)
    assert world.online() == {"A1"}
    site.adverts["A2"] = replace(good, at_the_door=GONE)
    world.collect(after=8 * DAY)
    assert {*world.asked} == {"A1", "A2"}
    site.adverts["A2"] = good
    world.collect(after=DAY + HOUR)
    assert world.online() == {"A1", "A2"}


@pytest.mark.parametrize(
    "trouble",
    [
        {"at_the_door": CLOSED},
        {"at_the_door": UNREADABLE},  # it leads nowhere, or comes in a form that nobody asked for
        {"in_the_page": UNREADABLE},
        {"in_the_page": KeyError("price")},
    ],
)
def test_a_page_that_can_not_be_read_is_shown_and_not_asked_for_at_every_pass(world, site, trouble):
    site.adverts["A1"] = replace(site.sell("A1", kind="house-5"), **trouble)
    assert world.collect().errors == ()
    listing = world.listing("A1")
    assert (listing.opened_at, listing.known.rooms, listing.known.price) == (START, 5, None)
    assert world.outcomes("A1") == {1: Outcome.TO_CHECK}
    assert world.state().status is SourceStatus.WORKING
    world.collect(after=HOUR)
    assert world.asked == []


@pytest.mark.parametrize("trouble", [{"at_the_door": GONE}, {"in_the_page": GONE}])
def test_a_page_that_leads_nowhere_alone_proves_nothing(world, site, trouble):
    """The site may be out of order: its listing stays, until another one can be seen."""
    site.sell("A1")
    world.collect()
    site.adverts["A1"] = replace(site.sell("A1"), **trouble)
    assert world.collect(after=DAY + HOUR).errors == ()
    assert (world.online(), world.asked) == ({"A1"}, ["A1"])
    assert world.listing("A1").known.price == 300_000
    world.collect(after=HOUR)
    assert world.asked == [], "once a day, like the others"
    site.sell("A2")
    world.collect(after=DAY)
    assert (world.online(), world.asked) == ({"A1", "A2"}, ["A2", "A1"])
    world.collect(after=DAY + HOUR)
    assert (world.online(), world.asked) == ({"A2"}, ["A1", "A2"])


def test_a_position_that_the_town_denies_is_left_out(world, site):
    """Some sites put a home at sea, or in another region: its distances would all be wrong."""
    site.sell("right", latitude=47.23, longitude=-1.56)
    site.sell("wrong", latitude=46.12, longitude=5.46)
    site.sell("agency", city="Nantes", postcode="44000", latitude=48.11, longitude=-1.68)
    world.collect()
    spots = {
        name: (world.listing(name).known.latitude, world.listing(name).known.longitude)
        for name in ("right", "wrong", "agency")
    }
    assert spots == {"right": (47.23, -1.56), "wrong": (None, None), "agency": (None, None)}
    assert world.listing("wrong").known.price == 300_000, "the rest of the page is kept"


def test_a_page_that_says_sold_needs_no_other_one(world, site):
    site.sell("A1").in_the_page = SOLD
    world.collect()
    assert (world.online(), world.state().status) == (set(), SourceStatus.WORKING)


def test_a_text_that_announces_the_sale_counts_as_much_as_the_page(world, site):
    site.sell("A1").description = "*** Sous compromis *** Maison de trois chambres."
    site.sell("A2").description = "Maison vendue louée."
    world.collect()
    assert (world.online(), world.state().status) == ({"A2"}, SourceStatus.WORKING)
    site.adverts["A2"].description = "VENDU avec notre agence. Maison de trois chambres."
    world.collect(after=DAY + HOUR)
    assert world.online() == set(), "a home that the user follows may be sold too"


@pytest.mark.parametrize("trouble", [{"at_the_door": GONE}, {"in_the_page": GONE}])
def test_a_site_out_of_order_does_not_empty_what_the_user_follows(world, site, trouble):
    """It sends every page to « Nous revenons bientôt », or answers 404 everywhere."""
    names = [f"A{n}" for n in range(8)]
    site.sell(*names)
    world.collect()
    for name in names:
        site.adverts[name] = replace(site.adverts[name], **trouble)
    assert "Scout garde ce qu'il connaît" in world.collect(after=DAY + HOUR).errors[0]
    assert len(world.asked) == 8, "five in a row, then three that were read the day before"
    assert world.online() == {*names}
    assert world.state().status is SourceStatus.CHANGED
    site.sell(*names[:-1])
    assert world.collect(after=DAY).errors == ()
    assert world.online() == {*names}
    assert world.collect(after=DAY + HOUR).errors == ()
    assert world.online() == {*names[:-1]}


def test_a_page_that_can_not_be_read_any_more_erases_nothing(world, site):
    site.sell("A1").states["pool"] = True
    world.collect()
    site.adverts["A1"].in_the_page = UNREADABLE
    world.collect(after=DAY + HOUR)
    listing = world.listing("A1")
    assert (listing.known.price, listing.known.pool) == (300_000, True)
    assert listing.opened_at == START + DAY + HOUR
    assert {fact.origin for fact in listing.facts} == {Origin.FIELD, Origin.ADDRESS}


def test_what_a_description_says_in_so_many_words_counts(world, site):
    site.sell("A1").description = "Belle maison semi-individuelle, avec jardin."
    world.collect()
    assert world.listing("A1").known.detached is False
    site.adverts["A1"].description = "Belle maison avec jardin."
    world.collect(after=DAY + HOUR)
    assert world.listing("A1").known.detached is None


def test_the_log_holds_the_detail_of_an_unreadable_page(world, site, caplog):
    advert = site.sell("A1")
    advert.in_the_page = KeyError("price")
    world.collect()
    (record,) = [one for one in caplog.records if one.levelno == logging.ERROR]
    assert record.exc_info[0] is KeyError
    assert advert.url in record.message


@pytest.mark.parametrize(
    ("kinds", "asked", "status"),
    [
        ("uxuxuu", 5, SourceStatus.CHANGED),  # the reader or the door: it is all the same
        ("uuuuruuuu", 9, SourceStatus.WORKING),  # one that is read starts the count again
        ("uuuuguu", 5, SourceStatus.CHANGED),  # one that is gone shows no listing either
        ("uuuusuuuu", 9, SourceStatus.WORKING),  # one that says « sold » does
        ("nnnnnnr", 7, SourceStatus.WORKING),  # and garages in a row are read very well
    ],
)
def test_five_unreadable_pages_in_a_row_mean_that_the_site_has_changed(
    world, site, kinds, asked, status
):
    for number, kind in reversed(list(enumerate(kinds))):
        advert = site.sell(f"A{number}")
        advert.in_the_page = {"u": UNREADABLE, "s": SOLD, "n": GARAGE}.get(kind)
        advert.at_the_door = {"x": UNREADABLE, "g": GONE}.get(kind)
    report = world.collect()
    assert world.asked == [f"A{number}" for number in range(asked)]
    assert (world.state().status, len(report.errors)) == (status, status is SourceStatus.CHANGED)


def test_what_is_no_home_is_never_shown(world, site):
    """The list of a small agency also has its garages, and only their pages tell."""
    site.sell(*(f"A{n}" for n in range(7)))
    for number in range(1, 7):
        site.adverts[f"A{number}"].in_the_page = GARAGE
    assert world.collect().errors == ()
    assert world.online() == {"A0"}
    world.collect(after=HOUR)
    assert world.asked == [], "asked again although the page has said what it is"


def test_a_list_that_keeps_many_homes_that_are_gone_is_no_site_in_trouble(world, site):
    """A page that showed its listing a moment ago still does: it is them, not the site."""
    site.sell(*(f"A{n}" for n in range(14)))
    for number in range(2, 13):
        site.adverts[f"A{number}"].at_the_door = GONE
    assert world.collect().errors == ()
    gone = [f"A{number}" for number in range(12, 1, -1)]
    assert world.asked == ["A13", *gone[:5], "A13", *gone[5:10], "A13", gone[10], "A1", "A0"]
    assert world.online() == {"A13", "A1", "A0"}
    assert world.state().status is SourceStatus.WORKING
    assert world.collect(after=DAY + HOUR).errors == ()
    assert world.online() == {"A13", "A1", "A0"}
    assert world.state().status is SourceStatus.WORKING


def test_a_home_gone_alone_in_its_pass_is_told_from_a_site_in_trouble(world, site):
    """Once the stock is read, a pass opens a page or two. The one that was read last tells."""
    site.sell("A0", "A1", "A2")
    world.collect()
    site.sell("A3").at_the_door = GONE
    world.collect(after=HOUR)
    assert (world.asked, world.online()) == (["A3", "A2"], {"A0", "A1", "A2"})


@pytest.mark.parametrize(("broken", "online"), [(2, 3), (3, 4)])
def test_a_witness_may_be_gone_too_so_three_are_heard(world, site, broken, online):
    site.sell("A0", "A1", "A2")
    world.collect()
    site.sell("A3").at_the_door = GONE
    for name in ["A2", "A1", "A0"][:broken]:
        site.adverts[name].at_the_door = GONE
    world.collect(after=HOUR)
    assert world.asked == ["A3", "A2", "A1", "A0"]
    assert len(world.online()) == online


@pytest.mark.parametrize("trouble", [SOLD, GARAGE])
def test_a_witness_that_is_sold_shows_that_the_site_works(world, site, trouble):
    site.sell("A0", "A1", "A2")
    world.collect()
    site.sell("A3").at_the_door = GONE
    site.adverts["A2"].in_the_page = trouble
    assert world.collect(after=HOUR).errors == ()
    assert (world.asked, world.online()) == (["A3", "A2"], {"A0", "A1"})


def test_a_witness_that_the_site_closed_to_robots_stops_nothing(world, site):
    site.sell("A0", "A1", "A2")
    world.collect()
    site.sell("A3").at_the_door = GONE
    site.adverts["A2"].at_the_door = CLOSED
    assert world.collect(after=HOUR).errors == ()
    assert (world.asked, world.online()) == (["A3", "A2", "A1"], {"A0", "A1", "A2"})
    assert world.state().status is SourceStatus.WORKING


def test_the_witness_is_asked_only_when_the_site_says_that_all_are_gone(world, site):
    """One that can't be read may mean that the site has changed since."""
    site.sell(*(f"A{n}" for n in range(6)))
    for number in range(5):
        site.adverts[f"A{number}"].at_the_door = GONE
    site.adverts["A3"].at_the_door, site.adverts["A3"].in_the_page = None, UNREADABLE
    assert len(world.collect().errors) == 1
    assert world.asked == ["A5", "A4", "A3", "A2", "A1", "A0"]
    assert len(world.online()) == 6


def test_without_a_page_left_for_the_witness_all_is_asked_again_the_day_after(world, site):
    site.sell("A0")
    world.collect()
    site.sell(*(f"B{n}" for n in range(6)))
    for number in range(5):
        site.adverts[f"B{number}"].at_the_door = GONE
    world.limit = 7
    assert world.collect(after=HOUR).errors == ()
    assert world.asked == ["B5", "B4", "B3", "B2", "B1", "B0", "B5"]
    assert world.sent[-1] == "B5" and len(world.online()) == 7
    assert world.state().status is SourceStatus.WORKING
    world.limit = 300
    world.collect(after=DAY + HOUR)
    assert set(world.asked) >= {"B4", "B3", "B2", "B1", "B0"}
    assert world.online() == {"A0", "B5"}


@pytest.mark.parametrize(
    "then",
    [
        {"at_the_door": GONE},
        {"at_the_door": UNREADABLE},
        {"in_the_page": UNREADABLE},
        {"leads_to": "A9"},
    ],
)
def test_a_site_that_breaks_down_in_the_middle_of_a_pass_empties_nothing(world, site, then):
    """Its first page showed a listing, and no longer does."""
    site.sell(*(f"A{n}" for n in range(6)))
    site.sell("A9").at_the_door = GONE
    for number in range(5):
        site.adverts[f"A{number}"].at_the_door = GONE

    def breaks_down(name):
        if name == "A4":
            for key, value in then.items():
                setattr(site.adverts["A5"], key, value)

    world.on_page = breaks_down
    assert len(world.collect().errors) == 1
    assert world.asked == ["A9", "A5", "A4", "A3", "A2", "A1", "A0", "A5"]
    assert world.state().status is SourceStatus.CHANGED
    assert len(world.online()) == 6


def test_a_site_that_changed_is_tried_with_one_page_a_pass_until_it_can_be_read(world, site):
    site.sell(*(f"A{n}" for n in range(8)))
    for advert in site.adverts.values():
        advert.in_the_page = UNREADABLE
    assert "Scout ne reconnaît plus les pages de ce site" in world.collect().errors[0]
    assert world.asked == ["A7", "A6", "A5", "A4", "A3"]
    assert len(world.collect(after=HOUR).errors) == 1
    assert world.asked == ["A2"]
    site.adverts["A1"].in_the_page = None
    assert world.collect(after=HOUR).errors == ()
    assert world.asked == ["A1", "A0"]
    assert world.state().status is SourceStatus.WORKING


def test_a_site_that_changed_stays_so_when_nothing_is_left_to_open(world, site):
    site.sell(*(f"A{n}" for n in range(5)))
    for advert in site.adverts.values():
        advert.in_the_page = UNREADABLE
    world.collect()
    assert len(world.collect(after=HOUR).errors) == 1
    assert (world.asked, world.state().status) == ([], SourceStatus.CHANGED)


def test_unreadable_pages_add_up_from_one_pass_to_the_next(world, site):
    """Once the stock is read, a pass opens a page or two: they are enough to tell."""
    statuses = []
    for number in range(5):
        site.sell(f"A{number}").in_the_page = UNREADABLE
        world.collect(after=HOUR)
        statuses.append(world.state().status)
    assert statuses == [SourceStatus.WORKING] * 4 + [SourceStatus.CHANGED]


# --- A site in trouble at a page ------------------------------------------------


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (SiteRefusedError("Ce site a dit non."), SourceStatus.PAUSED),
        (RuntimeError("secret"), SourceStatus.CHANGED),
    ],
)
def test_a_site_in_trouble_is_left_at_once(world, site, failure, status):
    site.sell("A1", "A2")
    site.adverts["A2"].at_the_door = failure
    assert len(world.collect().errors) == 1
    assert world.asked == ["A2"]
    assert world.state().status is status
    assert world.online() == {"A1", "A2"}


@pytest.mark.parametrize(("failing", "trouble"), [("A2", SILENT), ("A2", BROKEN), ("A1", BROKEN)])
def test_a_page_on_which_the_site_always_fails_stops_nobody(world, site, failing, trouble):
    """Another one comes after it, or the site itself says that this one is broken."""
    site.sell("A1", "A2")
    site.adverts[failing].at_the_door = trouble
    assert world.collect().errors == ()
    assert world.asked == ["A2", "A1"]
    assert world.outcomes(failing) == {1: Outcome.TO_CHECK}
    assert world.state().status is SourceStatus.WORKING
    world.collect(after=HOUR)
    assert world.asked == []


@pytest.mark.parametrize(
    ("silent", "trouble"), [(["A1"], SILENT), (["A3", "A2"], SILENT), (["A3", "A2"], BROKEN)]
)
def test_a_site_that_no_longer_answers_is_asked_again_for_the_same_pages(
    world, site, silent, trouble
):
    """The last page, or two in a row: nothing says that the pages are at fault. But the others
    go first."""
    site.sell("A1", "A2", "A3")
    for name in silent:
        site.adverts[name].at_the_door = trouble
    assert len(world.collect().errors) == 1
    assert world.asked[-len(silent) :] == silent
    assert world.state().status is SourceStatus.UNREACHABLE
    for name in silent:
        assert world.listing(name).opened_at is None
        site.adverts[name].at_the_door = None
    world.collect(after=HOUR)
    assert world.asked[-len(silent) :] == silent
    assert world.state().status is SourceStatus.WORKING


@pytest.mark.parametrize("trouble", [SILENT, BROKEN])
def test_two_pages_that_never_answer_hold_nobody_up(world, site, trouble):
    site.sell("A1", "A2", "A3", "A4")
    for name in ("A3", "A4"):
        site.adverts[name].at_the_door = trouble
    assert len(world.collect().errors) == 1
    assert world.asked == ["A4", "A3"], "maybe the whole site: it is left alone"
    assert world.collect(after=HOUR).errors == ()
    assert world.asked == ["A2", "A1", "A4", "A3"]
    assert world.outcomes("A4") == world.outcomes("A3") == {1: Outcome.TO_CHECK}
    assert world.state().status is SourceStatus.WORKING
    assert world.collect(after=HOUR).errors == ()
    assert world.asked == []


def test_what_never_answers_is_shown_even_when_there_is_nothing_else(world, site):
    """A small agency with two homes for sale, and a page that breaks for each."""
    site.sell("A1", "A2")
    for advert in site.adverts.values():
        advert.at_the_door = SILENT
    for _ in range(2):
        assert len(world.collect(after=HOUR).errors) == 1
        assert world.asked == ["A2", "A1"]
        assert world.state().status is SourceStatus.UNREACHABLE
    assert world.outcomes("A2") == world.outcomes("A1") == {1: Outcome.TO_CHECK}
    for advert in site.adverts.values():
        advert.at_the_door = None
    assert world.collect(after=DAY + HOUR).errors == ()
    assert sorted(world.asked) == ["A1", "A2"], "their pages are read as soon as they answer"


def test_a_full_disk_is_not_an_unreadable_page(world, site, monkeypatch):
    site.sell("A1")
    save, failures = world.store.listings.save, [StoreError("Le disque est plein.")]

    def full_for_a_moment(draft, now, **options):
        if options.get("whole_page") and failures:
            raise failures.pop()
        return save(draft, now, **options)

    monkeypatch.setattr(world.store.listings, "save", full_for_a_moment)
    with pytest.raises(StoreError, match="Le disque est plein"):
        world.collect()
    assert world.listing("A1").opened_at is None
