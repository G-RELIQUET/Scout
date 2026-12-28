"""What a home has cost, all its listings together, and each time that it was lowered."""

from datetime import timedelta

import pytest

from scout.core.home import as_one, in_order
from scout.core.listing import Channel, PricePoint
from scout.core.price_story import Cause, drops, story, times_back
from tests.fakes import START, a_listing


def day(number):
    return START + timedelta(days=number)


def listing(number, *prices, source="safti", came=0, gone=None, **options):
    """``prices``: what it asked, each with its day. The first one is asked as it comes."""
    points = [(came, one) if isinstance(one, int) else one for one in prices]
    options = {
        "id": number,
        "external_id": f"A{number}",
        "source": source,
        "first_seen_at": day(came),
        "last_seen_at": day(gone or 90),
        "withdrawn_at": None if gone is None else day(gone),
        "prices": tuple(PricePoint(price, day(at)) for at, price in points),
    } | options
    return a_listing(price=points[-1][1] if points else None, options=options)


def told(*listings):
    """The prices of the home, then what each drop that holds is about."""
    steps = story(listings)
    found = [(one.before, one.price, one.cause, one.was_id, one.listing_id) for one in drops(steps)]
    return [step.price for step in steps], found


def test_a_listing_that_asks_less():
    alone = listing(1, 320_000, (10, 310_000), (40, 299_000))
    assert told(alone) == (
        [320_000, 310_000, 299_000],
        [(320_000, 310_000, Cause.LOWERED, 1, 1), (310_000, 299_000, Cause.LOWERED, 1, 1)],
    )
    assert [step.since for step in story([alone])] == [day(0), day(10), day(40)]


@pytest.mark.parametrize("gone", [20, 33])  # before the next one, or a few surveys after it
@pytest.mark.parametrize("source", ["safti", "orpi"])
def test_a_home_put_back_on_sale_for_less(gone, source):
    """Neither of its two listings has ever changed its price."""
    first, back = listing(1, 320_000, gone=gone), listing(2, 299_000, came=30, source=source)
    prices, found = told(first, back)
    assert (prices, found) == ([320_000, 299_000], [(320_000, 299_000, Cause.RELISTED, 1, 2)])
    assert times_back([back, first]) == (source == "safti")  # the other is a new agency


def test_another_agency_asks_less():
    first, other = listing(1, 320_000), listing(2, 310_000, came=30, source="orpi")
    assert told(first, other)[1] == [(320_000, 310_000, Cause.ELSEWHERE, 1, 2)]
    assert times_back([first, other]) == 0


def test_one_that_goes_long_after_was_there_beside_it():
    first, other = listing(1, 320_000, gone=60), listing(2, 310_000, came=30)
    assert told(first, other)[1] == [(320_000, 310_000, Cause.ELSEWHERE, 1, 2)]


@pytest.mark.parametrize(
    ("before", "price", "rings"),
    [
        (300_000, 299_000, True),
        (300_000, 299_001, False),  # rounded
        (300_000, 150_000, True),
        (300_000, 149_999, False),  # a figure is missing, or it is another sale
        (300_000, 310_000, False),
    ],
)
def test_what_a_listing_has_to_give_up(before, price, rings):
    assert bool(told(listing(1, before, (10, price)))[1]) is rings


@pytest.mark.parametrize(("price", "rings"), [(297_000, True), (297_001, False)])
def test_the_fees_of_another_agency_are_no_drop(price, rings):
    prices, found = told(listing(1, 300_000), listing(2, price, came=30, source="orpi"))
    assert (prices, bool(found)) == ([300_000, price] if rings else [price], rings)


def test_a_price_already_asked_does_not_ring_again():
    """A site shows it with its fees, then without, every other day."""
    flickers = listing(1, 312_000, (1, 300_000), (2, 312_000), (3, 300_000))
    assert told(flickers) == (
        [312_000, 300_000, 312_000, 300_000],
        [(312_000, 300_000, Cause.LOWERED, 1, 1)],
    )


def test_a_home_back_at_a_price_it_had_does_not_ring():
    dear, gone = listing(1, 310_000), listing(2, 300_000, gone=20, source="orpi")
    back = listing(3, 300_000, came=40, source="orpi")
    assert told(dear, gone, back) == ([300_000, 310_000, 300_000], [])


def test_the_cheapest_goes_and_the_other_gives_in():
    """The first has asked less than that, but this seller never had."""
    gone = listing(1, 300_000, gone=20, source="orpi")
    stays = listing(2, 320_000, (40, 305_000))
    assert told(gone, stays) == (
        [300_000, 320_000, 305_000],
        [(320_000, 305_000, Cause.LOWERED, 2, 2)],
    )


def test_a_drop_taken_back_no_longer_holds():
    assert told(listing(1, 320_000, (10, 300_000), (20, 325_000)))[1] == []
    assert told(listing(1, 320_000, (10, 300_000), (20, 310_000)))[1] != []


@pytest.mark.parametrize("options", [{"starting_stock": True, "came": 30}, {"came": 0}])
def test_one_that_was_there_all_along_begins_the_story_again(options):
    """A site turned on today, or two agencies found on the same day."""
    first, other = listing(1, 320_000, (10, 315_000)), listing(2, 299_000, source="orpi", **options)
    prices, found = told(first, other)
    assert (prices, found) == ([299_000], [])
    assert story([first, other])[0].since == day(0)


def test_an_alert_says_nothing_beside_a_page_that_was_read():
    """Anybody may have written it."""
    page = listing(1, 320_000)
    alert = listing(2, 250_000, came=30, channel=Channel.MAIL, opened_at=None, source="seloger")
    assert told(page, alert) == ([320_000], [])
    assert told(alert) == ([250_000], [])


def test_it_keeps_its_last_price_while_it_is_not_for_sale():
    first, back = listing(1, 320_000, gone=10), listing(2, 330_000, came=60)
    assert told(first, back) == ([320_000, 330_000], [])
    assert times_back([first, back]) == 1


def test_a_listing_sold_as_its_last_price_was_read():
    sold = listing(1, 320_000, (10, 300_000), gone=10)
    assert told(sold)[0] == [320_000, 300_000]
    assert told(sold, listing(2, 310_000, came=40))[0] == [320_000, 300_000, 310_000]


def test_no_price_no_story():
    assert told(listing(1)) == ([], [])
    assert told(listing(1), listing(2, 300_000, came=5)) == ([300_000], [])


def test_the_home_has_the_prices_of_all_its_listings():
    first, back = listing(1, 320_000, gone=20), listing(2, 299_000, came=30)
    whole = as_one(in_order([first, back]))
    assert (whole.id, whole.known.price) == (2, 299_000)
    assert [point.price for point in whole.prices] == [320_000, 299_000]


def test_the_last_price_is_the_one_on_the_page():
    """The cheapest comes first only among those whose page was read: see ``in_order``."""
    read = listing(1, 320_000)
    unread = listing(2, 299_000, came=30, opened_at=None)
    assert as_one(in_order([read, unread])).prices == read.prices
    silent = listing(3, came=40)
    assert as_one(in_order([silent])).prices == ()
