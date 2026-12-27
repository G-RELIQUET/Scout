"""Several listings of one home, seen as one."""

from datetime import timedelta

import pytest

from scout.core.home import as_one, in_order
from scout.core.listing import Fact, Origin, OutdoorSpace, SaleForm
from tests.fakes import START, a_listing

DAY = timedelta(days=1)


def listing(number, **more):
    options = {"id": number, "external_id": f"A{number}"} | more.pop("options", {})
    return a_listing(options=options, **more)


def test_the_cheapest_speaks_for_the_home():
    dear, cheap = listing(1, price=310_000), listing(2, price=299_000)
    assert in_order([dear, cheap]) == (cheap, dear)
    assert in_order([cheap, dear]) == (cheap, dear)


@pytest.mark.parametrize(
    ("better", "worse"),
    [
        ({}, {"options": {"withdrawn_at": START}}),  # still online
        ({}, {"options": {"opened_at": None}}),  # its page was read
        ({}, {"price": None}),  # it gives its price
    ],
)
def test_a_lower_price_is_not_all_that_counts(better, worse):
    first, second = listing(2, **({"price": 310_000} | better)), listing(1, **{"price": 1} | worse)
    assert in_order([second, first]) == (first, second)


def test_two_equals_keep_their_places():
    """Whatever the order in which they were seen last."""
    old, new = (
        listing(n, price=300_000, options={"last_seen_at": START - n * DAY}) for n in (1, 2)
    )
    assert in_order([new, old]) == in_order([old, new]) == (old, new)


def test_a_home_alone_is_its_listing():
    alone = listing(1, price=300_000)
    assert as_one([alone]) is alone


def test_the_others_complete_what_the_first_does_not_say():
    first = listing(1, price=299_000, living_area=112, land_area=None)
    other = listing(2, price=310_000, living_area=115, land_area=640, rooms=5)
    last = listing(3, price=320_000, land_area=650, year_built=1998)
    known = as_one([first, other, last]).known
    assert (known.living_area, known.land_area) == (112, 640), "the first one that says it"
    assert (known.rooms, known.year_built) == (5, 1998)


def test_the_most_trusted_of_another_listing_is_taken():
    first = listing(1, price=299_000)
    other = a_listing(
        Fact("land_area", 600, Origin.TEXT, "600 m² environ"),
        options={"id": 2},
        land_area=640,
        price=310_000,
    )
    assert as_one([first, other]).known.land_area == 640


@pytest.mark.parametrize(
    ("first", "other", "name", "value"),
    [
        ({"rooms": 3, "bedrooms": 3}, {"rooms": 5, "bedrooms": 3}, "rooms", 5),
        ({"rooms": 1, "bedrooms": 1}, {"rooms": 2, "bedrooms": 1}, "bedrooms", 1),
        ({"rooms": 1}, {"rooms": 3, "bedrooms": 1}, "rooms", 3),
        ({"rooms": 1}, {"rooms": 3, "bedrooms": 1}, "bedrooms", 1),
        ({"rooms": 4}, {"rooms": 5, "bedrooms": 3}, "rooms", 4),  # this one does make sense
        ({"garden_area": 433}, {"garden_area": 330}, "garden_area", 330),
    ],
)
def test_what_makes_no_sense_in_the_first_leaves_the_word_to_the_others(first, other, name, value):
    """What its page shows, and what the criteria go by."""
    house = {"kind": "house", "land_area": 433}
    both = [listing(1, price=299_000, **house | first), listing(2, price=310_000, **house | other)]
    assert getattr(as_one(both).known, name) == value


def test_two_listings_may_give_the_same_count_that_makes_no_sense():
    said = {"rooms": 1}, {"rooms": 1}, {"rooms": 3, "bedrooms": 1}
    home = [listing(n, price=300_000 + n, **counts) for n, counts in enumerate(said, 1)]
    assert as_one(home).known.rooms == 3


@pytest.mark.parametrize(("name", "value"), [("rooms", 5), ("bedrooms", 3)])
def test_a_single_count_is_enough(name, value):
    known = as_one([listing(1, price=299_000), listing(2, price=310_000, **{name: value})]).known
    assert (known.rooms, known.bedrooms) == ((5, None) if name == "rooms" else (None, 3))


def test_a_price_and_photos_stay_those_of_one_listing():
    first = listing(1, price=None, options={"photos": ()})
    other = listing(
        2, price=310_000, photo_count=12, options={"photos": ("https://a.example/1.jpg",)}
    )
    whole = as_one([first, other])
    assert (whole.known.price, whole.known.photo_count) == (None, None)
    assert whole.photos == other.photos, "better the photos of another agency than none"


def test_every_text_counts():
    first = listing(1, options={"title": "Maison", "description": "Belle maison."})
    other = listing(2, options={"title": "Viager occupé", "description": "Avec véranda."})
    mute = listing(3, options={"title": "", "description": ""})
    whole = as_one([first, mute, other])
    assert (whole.title, whole.description) == (
        "Maison",
        "Belle maison.\n\nViager occupé\nAvec véranda.",
    )


def test_a_home_is_as_old_as_its_first_listing():
    new = listing(1, options={"first_seen_at": START + 9 * DAY, "last_seen_at": START + 9 * DAY})
    old = listing(
        2,
        options={"published_at": START - DAY, "starting_stock": True, "last_seen_at": START + DAY},
    )
    whole = as_one([new, old])
    assert (whole.first_seen_at, whole.last_seen_at) == (START, START + 9 * DAY)
    assert (whole.published_at, whole.starting_stock) == (START - DAY, True)


def test_what_is_no_longer_online_no_longer_counts():
    gone = {"withdrawn_at": START, "title": "Viager", "starting_stock": True}
    forms = {"sale_forms": frozenset({SaleForm.LIFE_ANNUITY})}
    first, sold = listing(1, price=300_000), listing(2, pool=True, options=gone, **forms)
    assert as_one([first, sold]) is first
    last = listing(3, options=gone, outdoor_spaces=frozenset({OutdoorSpace.TERRACE}))
    whole = as_one([sold, last])
    assert whole.known.pool and whole.known.outdoor_spaces, "unless none of them is"


@pytest.mark.parametrize(
    ("first", "second", "whole"),
    [
        ({"read_at": START}, {"read_at": START + DAY}, START + DAY),
        ({"read_at": START}, {"read_at": None}, None),
        ({"read_at": START}, {"read_at": None, "description": ""}, START),
        ({"read_at": None, "description": ""}, {"read_at": None, "description": ""}, None),
    ],
)
def test_a_home_is_read_once_all_its_texts_are(first, second, whole):
    """One without a text has nothing to be read."""
    text = {"description": "Belle maison."}
    both = [listing(n, options=text | more) for n, more in ((1, first), (2, second))]
    assert as_one(both).read_at == whole
