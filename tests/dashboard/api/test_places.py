"""Towns from the file of Scout, addresses from the service of the IGN."""

import json
import logging

import httpx2
import pytest

from scout.core.logs import start_logging
from scout.core.paths import Home, prepare
from scout.dashboard.api.places import SERVICE

STREET = "12 rue des Lilas inventés"


def found(
    *labels: str, longitude: float = -1.55, latitude: float = 47.21, **properties: str
) -> dict:
    """What the IGN answers, with the fields that Scout does not read."""
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [longitude, latitude]},
                "properties": {"label": label, "score": 0.97, "type": "housenumber"} | properties,
            }
            for label in labels
        ],
        "query": STREET,
    }


@pytest.fixture
def towns(client):
    def ask(text: str) -> list[dict]:
        response = client.get("/api/towns", params={"text": text})
        assert response.status_code == 200, response.text
        return response.json()

    return ask


@pytest.fixture
def ask(client):
    return lambda text=STREET: client.get("/api/addresses", params={"text": text})


# --- Towns ----------------------------------------------------------------------


def test_a_town_comes_with_all_that_a_search_needs(towns):
    assert towns("nante")[0] == {
        "insee": "44109",
        "name": "Nantes",
        "postcode": "44000",
        "label": "Nantes (44000)",
        "latitude": pytest.approx(47.23, abs=0.02),
        "longitude": pytest.approx(-1.55, abs=0.02),
    }


@pytest.mark.parametrize("text", ["nantes", "44300", "NANTES", "Nantes"])
def test_a_town_is_found_by_its_name_or_any_of_its_postcodes(towns, text):
    assert towns(text)[0]["label"] == "Nantes (44000)"


def test_eight_towns_at_most(towns, client):
    assert len(towns("saint")) == 8
    assert towns("") == towns("z" * 100) == []
    assert client.get("/api/towns", params={"text": "z" * 101}).status_code == 422


def test_a_former_town_shows_the_postcode_of_the_one_it_joined(towns):
    (cordieux,) = towns("Cordieux")
    assert (cordieux["insee"], cordieux["label"]) == ("01120", "Cordieux (01120)")
    assert cordieux["postcode"] == towns("Montluel")[0]["postcode"]


def test_a_place_without_any_postcode_is_shown_all_the_same(towns):
    (crozet,) = towns("Archipel des Crozet")
    assert (crozet["postcode"], crozet["label"]) == ("", "Archipel des Crozet")


# --- Addresses ------------------------------------------------------------------


def test_an_address_is_asked_of_the_ign_and_of_nobody_else(ask, outside):
    asked = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        asked.append(request)
        return httpx2.Response(200, json=found(f"{STREET} 44000 Nantes", citycode="44109"))

    outside.web = answer
    assert ask("  12 rue  des Lilas inventés ").json() == [
        {
            "label": f"{STREET} 44000 Nantes",
            "latitude": 47.21,
            "longitude": -1.55,
            "insee": "44109",
        }
    ]
    (request,) = asked
    assert str(request.url.copy_with(query=None)) == SERVICE
    assert dict(request.url.params) == {"q": STREET, "limit": "5"}
    assert None not in request.extensions["timeout"].values()


def test_an_address_never_goes_where_the_ign_sends_it(ask, outside):
    hosts = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        hosts.append(request.url.host)
        return httpx2.Response(302, headers={"location": "https://elsewhere.example/"})

    outside.web = answer
    assert (ask().status_code, hosts) == (502, ["data.geopf.fr"])


def test_five_addresses_at_most(ask, outside):
    labels = [f"{number} {STREET}" for number in range(8)]
    outside.web = lambda request: httpx2.Response(200, json=found(*labels))
    assert [address["label"] for address in ask().json()] == labels[:5]


def test_an_address_without_the_code_of_its_town_is_worth_giving(ask, outside):
    outside.web = lambda request: httpx2.Response(200, json=found(STREET))
    assert [address["insee"] for address in ask().json()] == [None]


def test_an_address_that_nobody_knows_is_an_empty_list(ask, outside):
    outside.web = lambda request: httpx2.Response(200, json=found())
    assert (ask().status_code, ask().json()) == (200, [])


def test_a_text_too_short_is_not_sent(ask, outside):
    assert ask("ab").status_code == 422
    assert ask("a" * 201).status_code == 422
    assert ask("  a  ").json() == []  # nothing here may reach the web: ``outside`` would say so
    outside.web = lambda request: httpx2.Response(200, json=found(STREET))
    assert len(ask("lys").json()) == 1


def fails(error: Exception):
    def answer(request: httpx2.Request) -> httpx2.Response:
        raise error

    return answer


def says(content: object, status: int = 200):
    text = content if isinstance(content, str) else json.dumps(content)
    return lambda request: httpx2.Response(status, text=text)


@pytest.mark.parametrize(
    "web",
    [
        fails(httpx2.ConnectError(f"nobody at {SERVICE}?q={STREET}")),
        fails(httpx2.ReadTimeout(STREET)),
        says(found(STREET), 500),
        says({"code": 400, "detail": [STREET]}, 400),
        says("<html>Maintenance</html>"),
        says(""),
        says([STREET]),
        says({"features": None}),
        says({"features": [{"properties": {"label": STREET}}]}),
        says(found("")),
        *(says(found(STREET, longitude=away)) for away in (-180.1, 180.1)),
        *(says(found(STREET, latitude=away)) for away in (-90.1, 90.1)),
        says(found(STREET, longitude=float("nan"))),
        says(found(*[STREET] * 1000)),
    ],
)
def test_without_a_sensible_answer_a_town_is_offered_instead(ask, outside, web):
    outside.web = web
    response = ask()
    assert (response.status_code, response.json()["problems"]) == (502, [])
    assert "choisir une ville" in response.json()["message"]


@pytest.fixture
def log_file(private_home):
    """The log of the dashboard, with every detail."""
    home = Home(private_home)
    prepare(home)
    start_logging(home, verbose=True, name="dashboard.log")
    yield home.logs / "dashboard.log"
    scout = logging.getLogger("scout")
    for handler in [h for h in scout.handlers if isinstance(h, logging.FileHandler)]:
        scout.removeHandler(handler)
        handler.close()
    scout.setLevel(logging.NOTSET)


def test_the_address_asked_for_never_reaches_the_log(ask, outside, log_file, caplog):
    caplog.set_level(logging.DEBUG)
    outside.web = says(found(STREET))
    ask()
    outside.web = says({"detail": STREET}, 400)
    ask()
    log = log_file.read_text(encoding="utf-8")
    assert log.endswith("no address from the IGN: HTTPStatusError\n")
    assert "Lilas" not in log
    assert "Lilas" in caplog.text  # httpx2 says it to whoever listens, and Scout doesn't
