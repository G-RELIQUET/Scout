import math
import time
from datetime import UTC, datetime, timedelta
from html import escape

import pytest

from scout.core.geo import load_towns
from scout.core.listing import Kind, Origin
from scout.search.sources.text import facts, moment, number, plain, web_addresses
from tests.patience import in_time

FIELD = Origin.FIELD


def found(**values):
    return {fact.name: fact.value for fact in facts(FIELD, **values)}


# --- Numbers --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1 250 000,50 €", 1_250_000.5),
        ("399 000 €", 399_000),
        ("399\u202f000\u00a0€", 399_000),  # the two spaces of French typography
        ("399\u2009000 €", 399_000),
        ("1.250.000 €", 1_250_000),
        ("1.250.000,50 €", 1_250_000.5),
        ("1'250'000", 1_250_000),
        ("1’250’000", 1_250_000),
        ("Prix : 350000", 350_000),
        ("92.5 m²", 92.5),
        ("92,5 m²", 92.5),
        ("92 m2", 92),
        ("1 200m2 de terrain", 1_200),
        ("5 pièces", 5),
        ("T3", 3),
        ("T-3", 3),
        ("0", 0),
        ("-1", -1),
        ("−1", -1),  # with the true minus sign
        ("- 3 chambres", 3),
        ("R+3", 3),
        ("1.250", 1_250),  # thousands: three figures after the point
        ("1.25", 1.25),
        ("1.2505", 1.2505),
        ("1,250", 1.25),
    ],
)
def test_a_number_is_read_however_it_is_written(text, expected):
    assert number(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", "sur demande", "3 à 5", "3-5", "T4 de 92 m²", "12 34", "1,250,000", "3\n000", "1.5.2"],
)
def test_no_number_or_several_say_nothing(text):
    assert number(text) is None


def test_a_number_comes_back_as_it_is():
    assert (number(5), number(92.5), number(0)) == (5, 92.5, 0)


@pytest.mark.parametrize("value", [None, True, math.nan, math.inf, [5], {"value": 5}, "9" * 400])
def test_what_is_not_a_number_is_none(value):
    assert number(value) is None


# --- Texts ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("<p>Belle maison.</p>\n<p>Jardin au sud.</p>", "Belle maison.\nJardin au sud."),
        ("Belle maison.<br/>Jardin.<br><br>Garage.", "Belle maison.\nJardin.\n\nGarage."),
        ("<p>Belle maison.<br></p><p>Jardin.</p>", "Belle maison.\nJardin."),
        ("<p>Belle\n    maison</p>", "Belle maison"),  # a line break of the code is a space
        ("<ul><li>Cave</li><li>Garage</li></ul>", "Cave\nGarage"),
        ("<tr><td>Surface</td><td>92 m²</td></tr>", "Surface 92 m²"),
        ("<b>Belle</b> mai<i>son</i>", "Belle maison"),
        ("<style>p {}</style>Maison<script>var a = '<p>';</script>", "Maison"),
        ("Maison<!-- <p>cachée</p> -->", "Maison"),
        ("<![if !supportLists]>Maison<![endif]><?xml:namespace prefix = o />", "Maison"),
        ('<o:p>Maison</o:p> <st1:City w:st="on">Nantes</st1:City><br\n/>', "Maison Nantes"),
        ('<a href="/biens" class=vu>Maison</a> <img\nsrc="/1.jpg" alt="Vue" />', "Maison"),
        ("<span data-label>Maison</span> <video autoplay muted></video>", "Maison"),
    ],
)
def test_html_becomes_what_a_person_would_copy(html, expected):
    assert plain(html) == expected


@pytest.mark.parametrize("nothing", [None, "", " \n ", "<p></p>", 5])
def test_nothing_to_read_is_an_empty_text(nothing):
    assert plain(nothing) == ""


def test_a_text_without_tags_keeps_its_lines_and_its_signs():
    text = "Belle maison\nMoins de < 50 m² & plus de > 3 pièces : ?a=1&param=2"
    assert plain(text) == text


@pytest.mark.parametrize("text", ["<Maison de 120 m² à 243 000 €>", "<A vendre\nmaison>"])
def test_words_between_brackets_are_no_tag(text):
    assert plain(f"<p>{escape(text)}</p>") == " ".join(text.split())
    assert plain(escape(text)) == text


def test_entities_are_read_even_written_twice():
    assert plain("&Eacute;t&eacute; &#233;t&#xE9;") == "Été été"
    assert plain("&amp;eacute;t&amp;eacute;") == "été"
    assert plain("&lt;p&gt;Cave&lt;/p&gt;&lt;p&gt;Garage&lt;/p&gt;") == "Cave\nGarage"
    assert plain(escape('<a href="/1" class=vu><b>Cave</b></a><img src=1 />')) == "Cave"


def test_spaces_and_empty_lines_are_reduced():
    assert plain("  Belle \t\u00a0 maison \r\n\n \n\n Jardin ") == "Belle maison\n\nJardin"


def test_what_nobody_sees_is_removed():
    assert plain("Ap\u00adpar\u200bte\ufeffment\x00 \uf0a7 cave") == "Appartement cave"


def test_half_an_emoji_is_removed_and_a_whole_one_stays():
    clean = plain("\ud83d Maison \U0001f3e1")
    assert clean == "Maison \U0001f3e1"
    clean.encode()  # what SQLite does


def test_an_accent_written_apart_joins_its_letter():
    assert plain("re\u0301nove\u0301e") == "rénovée"


@pytest.mark.parametrize(
    "piece", ["<", "<a", "<!--", "<p> ", "</script ", "&", "&amp;", " ", "\n ", "e\u0301\u0327"]
)
def test_a_text_written_to_slow_the_reading_down_does_not(piece):
    start = time.process_time()
    plain(piece * 100_000)
    plain(f"&lt;a {piece.replace('<', 'b=') * 100_000}&gt;")
    in_time(time.process_time() - start, 3)


# --- Dates ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-04-21", datetime(2026, 4, 21, tzinfo=UTC)),
        (" 21/04/2026 ", datetime(2026, 4, 21, tzinfo=UTC)),
        ("21/04/2026 14:30", datetime(2026, 4, 21, 14, 30, tzinfo=UTC)),
        ("2026-04-21T00:00:00+00:00", datetime(2026, 4, 21, tzinfo=UTC)),
        ("2026-04-21T03:00:44.178Z", datetime(2026, 4, 21, 3, 0, 44, 178_000, tzinfo=UTC)),
        ("2026-04-21T01:00:00+02:00", datetime(2026, 4, 20, 23, tzinfo=UTC)),
    ],
)
def test_a_date_is_read_however_sites_write_it(text, expected):
    read = moment(text)
    assert read == expected
    assert read.tzinfo is UTC


@pytest.mark.parametrize(
    "value",
    [None, "", "hier", "31/02/2026", "2026-13-01", 20260421, "0001-01-01T00:00:00", "1970-01-01"],
)
def test_what_is_not_a_date_is_none(value):
    assert moment(value) is None


def test_a_date_in_the_future_is_none():
    now = datetime.now(UTC)
    assert moment((now + timedelta(days=2)).date().isoformat()) is None
    assert moment((now + timedelta(minutes=30)).isoformat()) is None
    assert moment("9999-12-31T23:59:59-10:00") is None


def test_the_day_that_has_begun_in_france_is_not_the_future():
    now = datetime.now(UTC)
    assert moment((now + timedelta(minutes=30)).replace(tzinfo=None).isoformat()) is not None


# --- Addresses of photos --------------------------------------------------------


def test_photos_are_https_addresses_each_one_once_in_order():
    values = ["https://a.example/2.jpg", "http://a.example/3.jpg", " https://a.example/1.jpg "]
    assert web_addresses([*values, *values, None, 5, {}, "/4.jpg"]) == (
        "https://a.example/2.jpg",
        "https://a.example/1.jpg",
    )


def test_no_more_photos_than_the_limit():
    addresses = [f"https://a.example/{n}.jpg" for n in range(50)]
    assert web_addresses(addresses) == tuple(addresses[:40])
    assert web_addresses(addresses, limit=3) == tuple(addresses[:3])


@pytest.mark.parametrize(
    "address",
    [
        "https://photos.agence.example/1.jpg",
        "https://cdn-2.my_site.agence.example.:443/1.jpg?size=(300x200)&at=@2x",
        "https://xn--agence-t-i1a.example/1.jpg",
        "https://agence-été.example/1.jpg",
        "https://photos.immo/1.jpg",
        "https://a.example/192.168.1.1/localhost.jpg",
    ],
)
def test_a_photo_is_on_a_site(address):
    assert web_addresses([address]) == (address,)


@pytest.mark.parametrize(
    "door",
    [
        "192.168.1.1",
        "192.168.1.1.",
        "127.0.0.1:8443",
        "127.1",
        "2130706433",
        "0x7f000001",
        "0x7f.0.0.0x1",
        "1.1.1.1",  # no agency goes by a number
        "[::1]",
        "[::ffff:127.0.0.1]",
        "localhost",
        "LOCALHOST.",
        "localhost.localdomain",
        "box.LAN",
        "nas.local",
        "nas.local.",
        "router.home",
        "router.home.arpa",
        "wiki.corp",
        "db.internal",
        "a.example:8443",
        "a.example:99999",
        "a.example:x",
        "a.example@192.168.1.1",
        "me:secret@a.example",
        "a.example\\@192.168.1.1",
        "192.168.1.1%2f.a.example",
        "192.168.1.1\N{IDEOGRAPHIC FULL STOP}",
        "a..example",
        ".example",
        "",
        "[",
    ],
)
def test_the_browser_of_the_user_is_never_sent_to_their_own_network(door):
    """It opens a photo by itself, as soon as the listing is shown."""
    assert web_addresses([f"https://{door}/reboot?now=1.jpg"]) == ()


def test_a_photo_without_a_name_of_site_is_none():
    assert web_addresses(["https:///192.168.1.1/a.jpg", "https:a.example/a.jpg", "https://"]) == ()


def test_a_single_photo_may_come_without_a_list_and_none_as_well():
    assert web_addresses("https://a.example/1.jpg") == ("https://a.example/1.jpg",)
    assert web_addresses(None) == ()


# --- Facts ----------------------------------------------------------------------


def test_values_become_facts_of_this_origin():
    read = facts(Origin.ADDRESS, price="399 000 €", rooms="5", living_area=None)
    assert [(f.name, f.value, f.origin) for f in read] == [
        ("price", 399_000, Origin.ADDRESS),
        ("rooms", 5, Origin.ADDRESS),
    ]


def test_every_kind_of_value_is_read():
    values = {
        "kind": "house",
        "city": " Nantes ",
        "living_area": "92,5 m²",
        "outdoor_spaces": {"balcony"},
        "storage_rooms": set(),
        "garden": True,
        "lift": False,
        "energy_class": "d",
        "latitude": "47.218",
        "longitude": "-1,553",
    }
    assert found(**values) == {
        "kind": Kind.HOUSE,
        "city": "Nantes",
        "living_area": 92.5,
        "outdoor_spaces": {"balcony"},
        "storage_rooms": set(),
        "garden": True,
        "lift": False,
        "energy_class": "D",
        "latitude": 47.218,
        "longitude": -1.553,
    }


@pytest.mark.parametrize(
    "values",
    [
        {"city": None},
        {"city": "  "},
        {"city": 44},
        {"kind": "castle"},
        {"kind": ["house"]},
        {"postcode": 44000},
        {"rooms": "5,5"},
        {"rooms": "3 à 5"},
        {"rooms": True},
        {"lift": "oui"},
        {"lift": 1},
        {"outdoor_spaces": "balcony"},
        {"outdoor_spaces": {"moat"}},
        {"price": math.nan},
        {"living_area": 10**400},
        {"latitude": "nord", "longitude": 2.0},
    ],
)
def test_a_value_that_says_nothing_or_of_the_wrong_type_is_left_out(values):
    assert found(**values) == {}


@pytest.mark.parametrize(
    "name",
    ["price", "living_area", "land_area", "garden_area", "rooms", "condo_fees", "year_built"],
)
def test_zero_means_not_filled_in(name):
    assert found(**{name: 0}) == {}
    assert found(**{name: "0"}) == {}


@pytest.mark.parametrize("name", ["bedrooms", "bathrooms", "floor", "parking_spaces"])
def test_zero_has_a_meaning_elsewhere(name):
    assert found(**{name: 0}) == {name: 0}


def test_no_bedroom_among_several_rooms_is_a_field_left_empty():
    """Read as a fact, it would discard the home of someone who wants two of them."""
    assert found(rooms=1, bedrooms=0) == {"rooms": 1, "bedrooms": 0}
    assert found(rooms=5, bedrooms=0) == {"rooms": 5}
    assert found(rooms=5, bedrooms=3) == {"rooms": 5, "bedrooms": 3}


def test_a_house_is_on_no_floor():
    """The one that a site gives is upstairs: « 1er étage » would be said of the whole house."""
    storey = {"floor": 1, "top_floor": True}
    assert found(kind="house", **storey) == {"kind": Kind.HOUSE}
    assert found(kind="apartment", **storey) == {"kind": Kind.APARTMENT, **storey}
    assert found(**storey) == storey


@pytest.mark.parametrize(
    ("name", "lowest", "too_low", "highest", "too_high"),
    [
        ("price", 1_000, 999, 100_000_000, 100_000_001),
        ("living_area", 5, 4.9, 10_000, 10_001),
        ("land_area", 10, 1, 5_000_000, None),
        ("condo_fees", 12, 11, 50_000, None),
        ("rooms", 1, -1, 100, 101),
        ("bedrooms", 0, -1, 200, None),
        ("floor", -5, -6, 50, None),
        ("year_built", 1_000, 999, 2_100, 2_101),
        ("postcode", "01000", "1000", "97400", "974000"),
        ("postcode", "20000", "2A004", "99999", "44 000"),
        ("energy_class", "A", "@", "G", "H"),
    ],
)
def test_what_cannot_be_true_is_left_out(name, lowest, too_low, highest, too_high):
    assert found(**{name: lowest}) == {name: lowest}
    assert found(**{name: highest}) == {name: highest}
    assert found(**{name: too_low}) == found(**{name: too_high}) == {}


@pytest.mark.parametrize(
    "place",
    [
        {"latitude": 0, "longitude": 0},
        {"latitude": 40.7, "longitude": -74.0},  # New York
        {"latitude": -1.553, "longitude": 47.218},  # the wrong way round
        {"latitude": 47.218},
        {"longitude": -1.553},
    ],
)
def test_a_position_out_of_france_is_left_out(place):
    assert found(price=350_000, **place) == {"price": 350_000}


def test_every_town_of_france_and_of_its_departments_has_a_possible_position():
    territories = {"975", "977", "978", "984", "986", "987", "988", "989"}
    for town in load_towns().within(46.5, 2.5, 20_100):
        if town.insee[:3] not in territories:
            place = {"latitude": town.latitude, "longitude": town.longitude}
            assert found(**place) == place, town


def test_cents_are_rounded():
    assert found(price="399 000,00 €", condo_fees="1 840,60 €") == {
        "price": 399_000,
        "condo_fees": 1_841,
    }
    assert found(condo_fees=12 * 99.99) == {"condo_fees": 1_200}


def test_a_name_that_is_not_a_fact_is_a_mistake_of_the_reader():
    with pytest.raises(ValueError, match="colour"):
        facts(FIELD, price=350_000, colour=None)


def test_a_fact_read_in_a_text_goes_another_way():
    with pytest.raises(ValueError, match="quote"):
        facts(Origin.TEXT, price=350_000)
