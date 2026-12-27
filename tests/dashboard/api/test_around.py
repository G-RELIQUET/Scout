"""What the page of a home says of the places that count, of past sales and of the risks."""

from datetime import date, timedelta

import pytest

from scout.core.criteria import Level, Place, TravelMode, Trip
from scout.core.listing import Kind
from scout.core.market import Sales
from scout.core.public import Said, Service
from scout.core.state import SourceInfo, SourceStatus
from scout.core.travel import questions
from tests.fakes import START, a_search, a_square

NANTES = "44109"
HERE = {"latitude": 47.231612, "longitude": -1.548334}
SPOT = "47.232 -1.548"
WORK = Trip("Travail", Place("Nantes", 47.2382, -1.5603), minutes=30, level=Level.REQUIRED)
FAMILY = Trip("Famille", Place("Angers", 47.4784, -0.5632), TravelMode.WALK)
SOON, LONG = "5\u00a0min", "1\u00a0h\u00a045"
NOT_MEASURED = "L'IGN n'a pas encore calculé ce temps. Scout le lui demande quand il est en marche."
NOT_ASKED = (
    "Pas encore demandé. Scout le demande pour les biens qu'il retient, ceux qu'il vous laisse"
    " vérifier et ceux que vous suivez."
)
NOWHERE = "L'annonce ne dit pas sûrement dans quelle commune est ce bien."

REPORT = {
    "asked": {
        "flood": {"name": "inondation", "level": "", "here": False},
        "clay": {"name": "sols argileux", "level": "exposition forte", "here": True},
        "pollution": {"name": "sols pollués", "level": "", "here": None},
    },
    "others": [{"name": "radon", "level": "potentiel faible", "here": True}],
    "page": "https://exemple.fr/rapport",
}


@pytest.fixture
def page(client):
    def ask(home: int) -> dict:
        response = client.get(f"/api/estates/{home}")
        assert response.status_code == 200, response.text
        return response.json()

    return ask


@pytest.fixture
def around(add, page):
    """What the page says around a new invented house."""

    def ask(**facts) -> dict:
        return page(add(**facts))["around"]

    return ask


@pytest.fixture
def counts(store, search_id):
    """These places count for the search."""

    def give(*trips: Trip) -> None:
        store.searches.save(a_search(trips=trips, id=search_id), START)

    return give


@pytest.fixture
def drawn(store):
    """The IGN has answered about these trips: 0.01° a minute."""

    def draw(*trips: Trip) -> None:
        for trip in trips:
            said = {
                one: Said(answer=[list(it) for it in a_square(trip.to, 0.01 * minutes).points])
                for minutes, one in questions(trip).items()
            }
            store.public.keep(Service.TRIPS, said, START)

    return draw


@pytest.fixture
def sold(store):
    """Homes sold in Nantes at these prices per m², one of 100 m² and one of 120 m² for each."""

    def publish(*euros: int, kind: Kind = Kind.HOUSE) -> None:
        homes = tuple((one * area, area) for one in euros for area in (100, 120))
        found = Sales(date(2024, 7, 1), date(2026, 6, 30), {kind: homes})
        store.public.keep(Service.SALES, {NANTES: Said(answer=found.to_plain())}, START)

    return publish


def spaced(text: str) -> str:
    """With ordinary spaces."""
    return text.replace("\u00a0", " ").replace("\u202f", " ")


# --- Trips ----------------------------------------------------------------------------------------


def test_how_long_to_each_place_that_counts(counts, drawn, add, page):
    counts(WORK, FAMILY)
    drawn(WORK, FAMILY)
    found = page(add(**HERE))
    assert found["around"]["trips"] == [
        {"name": "Travail", "by": "car", "time": SOON, "rough": False, "missing": None},
        {"name": "Famille", "by": "walk", "time": LONG, "rough": False, "missing": None},
    ]
    assert found["card"]["trips"] == found["around"]["trips"]
    assert found["around"]["pins"] == [
        {"name": "Travail", "latitude": 47.2382, "longitude": -1.5603, "time": SOON},
        {"name": "Famille", "latitude": 47.4784, "longitude": -0.5632, "time": LONG},
    ]
    assert found["around"]["trips_source"] == (
        "Durées en voiture et à pied, sans les bouchons, de cinq en cinq minutes."
        " Itinéraires de l'IGN."
    )


def test_a_time_is_rough_when_only_the_town_is_known(counts, drawn, around):
    counts(WORK)
    drawn(WORK)
    (trip,) = around()["trips"]
    assert (trip["time"], trip["rough"]) == (SOON, True)


def test_further_than_all_that_scout_measures(counts, drawn, around):
    counts(WORK)
    drawn(WORK)
    (trip,) = around(city="Marseille", postcode="13008", insee="13208")["trips"]
    assert (spaced(trip["time"]), trip["missing"]) == ("plus de 3 h", None)


def test_why_there_is_no_time(counts, drawn, store, around):
    counts(WORK)
    (trip,) = around(**HERE)["trips"]
    assert (trip["time"], trip["missing"]) == (None, NOT_MEASURED)
    alone = "Aucune route près de cette adresse."
    store.public.keep(Service.TRIPS, {questions(WORK)[5]: Said(problem=alone)}, START)
    (trip,) = around(**HERE)["trips"]
    assert (trip["time"], trip["missing"]) == (None, alone)
    drawn(WORK)
    (trip,) = around(city=None, postcode=None, insee=None)["trips"]
    assert (trip["time"], trip["missing"]) == (None, NOWHERE)


def test_without_a_place_that_counts_nothing_is_said_of_trips(around):
    found = around(**HERE)
    assert (found["trips"], found["pins"], found["trips_source"]) == ([], [], None)


def test_a_place_that_two_searches_name_is_shown_once(store, counts, drawn, around):
    counts(WORK)
    again = Trip("travail", WORK.to, minutes=45, level=Level.WISHED)
    store.searches.save(a_search(name="Une autre", trips=(again, FAMILY)), START)
    drawn(WORK, FAMILY)
    assert [trip["name"] for trip in around(**HERE)["trips"]] == ["Travail", "Famille"]


def test_a_stopped_search_no_longer_counts(store, counts, around):
    counts(WORK)
    store.searches.save(
        a_search(name="Une autre", trips=(FAMILY,), active=False),
        START,
    )
    assert [trip["name"] for trip in around(**HERE)["trips"]] == ["Travail"]


# --- Past sales -----------------------------------------------------------------------------------


def test_a_price_beside_the_past_sales(sold, around):
    sold(2_000, 2_500, 3_000, 3_500, 4_000)
    found = around(price=297_000, living_area=110)
    assert found["no_market"] is None
    market = {
        name: spaced(it) if isinstance(it, str) else it for name, it in found["market"].items()
    }
    assert market == {
        "says": "10 % de moins que les ventes récentes",
        "asked": 2_700,
        "low": 2_500,
        "usual": 3_000,
        "high": 3_500,
        "sales": "10 maisons de 100 à 120 m² vendues dans cette commune, la moitié entre 2 500 et"
        " 3 500 €/m².",
        "source": "Ventes publiées par l'État, de juillet 2024 à juin 2026.",
    }


def test_flats_are_masculine(sold, around):
    sold(2_000, 2_500, 3_000, 3_500, 4_000, kind=Kind.APARTMENT)
    found = around(kind="apartment", price=300_000, living_area=100)
    assert spaced(found["market"]["sales"]).startswith("10 appartements de 100 à 120 m² vendus")


def test_why_there_is_nothing_to_compare_a_price_with(sold, around):
    found = around(price=300_000, living_area=100)
    assert found["market"] is None
    assert found["no_market"] == NOT_ASKED
    sold(3_000)
    assert "Trop peu" in around(price=300_000, living_area=100)["no_market"]
    assert around(living_area=100, price=None)["no_market"] == "Prix non précisé."


# --- Risks ----------------------------------------------------------------------------------------


def test_the_risks_with_their_source_and_their_day(store, around):
    asked_again = START + timedelta(days=200)
    store.public.keep(Service.RISKS, {SPOT: Said(answer=REPORT)}, START)
    store.public.failed(Service.RISKS, [SPOT], "Service fermé.", asked_again)
    found = around(**HERE)
    assert found["dangers"] == [
        {"finding": "met", "text": "Inondation : rien de connu ici"},
        {"finding": "not_met", "text": "Sols argileux : exposition forte"},
        {"finding": "unknown", "text": "Sols pollués"},
        {"finding": "not_met", "text": "Radon : potentiel faible"},
    ]
    assert found["no_dangers"] is None
    assert found["dangers_source"] == "Géorisques, consulté le 23 décembre 2026."
    assert found["dangers_page"] == "https://exemple.fr/rapport"


def test_a_low_risk_counts_for_nothing_and_is_still_told(store, around):
    """« Rien de connu » would be false: the report does speak of it."""
    clay = {"name": "sols argileux", "level": "exposition faible", "here": False}
    report = {"asked": {"clay": clay}, "others": [], "page": None}
    store.public.keep(Service.RISKS, {SPOT: Said(answer=report)}, START)
    found = around(**HERE)
    assert found["dangers"] == [{"finding": "met", "text": "Sols argileux : exposition faible"}]
    assert found["dangers_page"] is None


def test_risks_of_a_whole_town_are_said_to_be(store, around):
    store.public.keep(
        Service.RISKS,
        {NANTES: Said(answer=REPORT | {"whole_town": True}, dated=date(2026, 5, 1))},
        START,
    )
    found = around()
    assert found["dangers"][0]["text"] == "Inondation : rien de connu dans la commune"
    assert found["dangers_source"] == (
        "Géorisques, consulté le 1er mai 2026. Sur toute la commune : l'annonce ne dit pas où est"
        " le bien."
    )


def test_why_no_risk_is_shown(store, around):
    """A home that nobody asked about is not a home without risks."""
    found = around(**HERE)
    assert (found["dangers"], found["no_dangers"]) == ([], NOT_ASKED)
    store.public.failed(Service.RISKS, [SPOT], "Géorisques est fermé.", START)
    assert around(**HERE)["no_dangers"] == "Géorisques est fermé."
    assert around(city=None, postcode=None, insee=None)["no_dangers"] == NOWHERE


@pytest.mark.parametrize("service", list(Service))
def test_a_service_turned_off_or_in_trouble_says_so(store, counts, around, service):
    """In place of « not asked yet », which the user would wait for in vain."""
    closed = "Ce service est fermé pour le moment."
    before = dict.fromkeys(Service, NOT_ASKED) | {Service.TRIPS: NOT_MEASURED}
    counts(WORK)
    site = SourceInfo(key=service, label="Service", home="https://x.example", kinds=frozenset())
    store.sources.register([], [site])

    def says() -> str:
        found = around(**HERE, price=300_000, living_area=100)
        said = {
            Service.TRIPS: found["trips"][0]["missing"],
            Service.SALES: found["no_market"],
            Service.RISKS: found["no_dangers"],
        }
        assert all(said[other] == before[other] for other in Service if other is not service)
        return said[service]

    assert says() == before[service]
    store.sources.failed(service, START, SourceStatus.UNREACHABLE, closed)
    assert says() == closed
    store.sources.enable(service, enabled=False)
    assert says() == "Vous avez coupé ce service dans « Sources »."


# --- Where it is ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("facts", "spot"),
    [
        (HERE, (47.231612, -1.548334, 0, "Position donnée par l'annonce.")),
        (
            {"latitude": 47.23, "longitude": -1.55},
            (47.23, -1.55, 1_000, "Position approximative donnée par l'annonce"),
        ),
        ({}, (47.2382, -1.5603, 3_000, "L'annonce ne donne que la commune")),
    ],
)
def test_where_the_home_is_and_how_surely(around, facts, spot):
    latitude, longitude, metres, says = spot
    found = around(**facts)["spot"]
    assert (found["latitude"], found["longitude"], found["around"]) == (
        latitude,
        longitude,
        metres,
    )
    assert found["says"].startswith(says)


def test_nowhere_to_show(around):
    assert around(city=None, postcode=None, insee=None)["spot"] is None
