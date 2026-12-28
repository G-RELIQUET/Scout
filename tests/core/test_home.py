"""Several listings of one home, seen as one."""

from datetime import timedelta

import pytest

from scout.core.home import as_one, in_order
from scout.core.listing import Channel, Fact, Origin, OutdoorSpace, SaleForm
from tests.fakes import START, a_listing

DAY = timedelta(days=1)


def listing(number, **more):
    options = {"id": number, "external_id": f"A{number}"} | more.pop("options", {})
    return a_listing(options=options, **more)


def alert(number, said=None, **options):
    """A listing that Scout only knows by an e-mail, which says that."""
    values = {"kind": "house", "city": "Nantes"} | (said or {})
    facts = tuple(Fact(name, value, Origin.ADDRESS) for name, value in values.items())
    known = {"channel": Channel.MAIL, "opened_at": None, "facts": facts}
    return listing(number, options=known | options)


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


FORGED = {"price": 90_000, "living_area": 60, "rooms": 2, "land_area": 5_000, "pool": True}


def test_an_alert_proves_nothing_against_a_page():
    """Anyone may have written it."""
    page = listing(1, price=300_000, living_area=112)
    fake = alert(2, said=FORGED, title="Ruine", description="À démolir.", first_seen_at=START - DAY)
    whole = as_one([page, fake])
    assert whole.known == page.known
    assert (whole.title, whole.description) == (page.title, page.description)
    assert whole.first_seen_at == START - DAY, "but for how long it has been for sale"


def test_an_alert_says_more_than_another_alert():
    """Neither page was read: Scout has nothing better, and says where it comes from."""
    first = alert(1, said={"price": 299_000})
    other = alert(2, said={"price": 310_000, "land_area": 640}, description="Avec véranda.")
    whole = as_one([first, other])
    assert (whole.known.price, whole.known.land_area) == (299_000, 640)
    assert "Avec véranda." in whole.description


def test_an_alert_does_not_stop_the_other_listings_from_completing_the_first():
    first, other = listing(1, price=299_000), listing(3, price=310_000, land_area=640)
    whole = as_one([first, other, alert(2, said=FORGED)])
    assert (whole.known.land_area, whole.known.pool) == (640, None)


def test_an_alert_gives_its_photos_when_there_is_none():
    seen = {"photos": ("https://a.example/1.jpg",)}
    page, bare = listing(1, options={"photos": ("https://b.example/2.jpg",)}), listing(1)
    assert as_one([page, alert(2, **seen)]).photos == page.photos
    assert as_one([bare, alert(2, **seen)]).photos == seen["photos"]


@pytest.mark.parametrize("name", ["sale_forms", "sale_unsure"])
@pytest.mark.parametrize(
    ("page", "sure", "unsure"),
    [
        ({}, None, {"life_annuity", "tenanted"}),
        ({"sale_forms": frozenset()}, frozenset(), {"life_annuity", "tenanted"}),
        ({"sale_forms": frozenset({SaleForm.TENANTED})}, {"tenanted"}, {"life_annuity"}),
        (
            {"sale_unsure": frozenset({SaleForm.AUCTION})},
            None,
            {"auction", "life_annuity", "tenanted"},
        ),
    ],
)
def test_the_kind_of_sale_that_an_alert_tells_of_is_to_be_checked(name, page, sure, unsure):
    """It neither discards the home, nor is it hidden: it may well be true."""
    told = alert(2, said={name: frozenset({SaleForm.LIFE_ANNUITY, SaleForm.TENANTED})})
    known = as_one([listing(1, price=300_000, **page), told]).known
    assert (known.price, known.sale_forms, known.sale_unsure) == (300_000, sure, unsure)


def test_an_alert_that_says_nothing_new_of_the_sale_changes_nothing():
    forms = {"sale_forms": frozenset({SaleForm.TENANTED})}
    page = listing(1, price=300_000, **forms)
    assert as_one([page, alert(2, said=forms)]).known == page.known
    assert as_one([listing(1), alert(2)]).known.sale_unsure is None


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


def test_the_words_of_an_alert_keep_no_page_waiting():
    read = listing(1, options={"read_at": START})
    assert as_one([read, alert(2, description="Avec véranda.")]).read_at == START
