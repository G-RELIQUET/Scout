"""The sites that Scout reads, and what it asked them."""

from datetime import timedelta

import pytest

from scout.core.listing import Kind
from scout.core.scope import Scope
from scout.core.settings import SearchSettings, Settings
from scout.core.state import (
    LoopSnapshot,
    LoopStatus,
    RequestPurpose,
    SourceInfo,
    SourceStatus,
    Texts,
)
from tests.fakes import START

HOUR, DAY = timedelta(hours=1), timedelta(days=1)
PAGE, LIST, ROBOTS = RequestPurpose.PAGE, RequestPurpose.LIST, RequestPurpose.ROBOTS


@pytest.fixture(autouse=True)
def sites(store) -> None:
    """Two invented sites, as the first ``scout run`` leaves them."""
    store.sources.register(
        [
            SourceInfo(
                key=label.lower(),
                label=label,
                home=f"https://{label.lower()}.example",
                kinds=frozenset({Kind.LAND, Kind.HOUSE, Kind.APARTMENT}),
            )
            for label in ("Zénith", "Atlas")
        ]
    )


@pytest.fixture
def shown(client):
    """The sites by their key, as the page gets them."""
    return lambda: {site["key"]: site for site in client.get("/api/sources").json()}


@pytest.fixture
def turn(client):
    def send(key: str, enabled: bool) -> dict:
        response = client.put(f"/api/sources/{key}", json={"enabled": enabled})
        assert response.status_code == 200, response.text
        return response.json()

    return send


def test_before_the_first_run_there_is_no_site(client, store):
    store.sources.register([])
    assert client.get("/api/sources").json() == []


def test_a_site_shows_all_that_is_known_of_it(shown, add, store):
    assert list(shown()) == ["atlas", "zénith"]  # by name
    for _ in range(3):
        home = add(options={"source": "atlas"})
    store.listings.withdraw([store.board.estate(home).listings[0].id], START)
    store.sources.surveyed("atlas", START, listed=5200, unplaced=12, coverage=Scope())
    store.sources.worked("atlas", START)
    store.requests.start("atlas", PAGE, "https://atlas.example/1", START)
    assert shown()["atlas"] == {
        "key": "atlas",
        "label": "Atlas",
        "home": "https://atlas.example",
        "kinds": ["maison", "appartement", "terrain"],
        "enabled": True,
        "status": "working",
        "problem": None,
        "reserve": None,
        "paused_until": None,
        "tried_at": "2026-12-23T09:00:00Z",
        "surveyed_at": "2026-12-23T09:00:00Z",
        "listed": 5200,
        "unplaced": 12,
        "online": 2,
        "progress": None,
        "pages_today": 1,
        "pages_limit": 200,
    }


def test_a_site_never_read_says_nothing_yet(shown):
    site = shown()["atlas"]
    assert (site["status"], site["online"], site["pages_today"]) == ("new", 0, 0)
    assert {name for name, value in site.items() if value is None} == {
        *("problem", "reserve", "paused_until", "tried_at", "surveyed_at", "listed", "unplaced"),
        "progress",
    }


def test_a_site_read_town_by_town_says_how_far_it_is(shown, store):
    towns = [f"maison {number}" for number in range(3)]
    store.town_pages.want("atlas", towns)
    assert shown()["atlas"]["progress"] == 0
    for percent, town in zip((33, 66, None), towns, strict=True):
        store.town_pages.read("atlas", town, START, address="https://atlas.example/1", found=0)
        assert shown()["atlas"]["progress"] == percent
    assert shown()["zénith"]["progress"] is None


def test_a_site_tells_what_it_asks_about_its_texts(shown, store):
    store.sources.lets("atlas", Texts.NOT_BY_AI)
    store.sources.lets("zénith", Texts.EXTRACT)
    sites = shown()
    assert "pas lus par une IA" in sites["atlas"]["reserve"]
    assert "que le début" in sites["zénith"]["reserve"]


def test_a_site_that_refuses_says_until_when_it_is_left_alone(shown, store):
    store.sources.refused("atlas", START, START + DAY, "Ce site a refusé une page.")
    site = shown()["atlas"]
    assert (site["status"], site["problem"]) == ("paused", "Ce site a refusé une page.")
    assert site["paused_until"] == "2026-12-24T09:00:00Z"
    store.sources.failed("zénith", START, SourceStatus.UNREACHABLE, "Ce site ne répond pas.")
    assert shown()["zénith"]["problem"] == "Ce site ne répond pas."


def test_only_the_pages_of_the_last_24_hours_count(shown, store, clock):
    store.requests.start("atlas", PAGE, "https://atlas.example/1", START - HOUR)
    store.requests.start("atlas", PAGE, "https://atlas.example/2", START)
    store.requests.start("atlas", LIST, "https://atlas.example/list.xml", START)
    store.requests.start("zénith", PAGE, "https://zenith.example/1", START)
    assert shown()["atlas"]["pages_today"] == 2
    clock.computer_sleeps(DAY - HOUR / 2)
    assert shown()["atlas"]["pages_today"] == 1


def test_the_limit_shown_is_the_one_that_the_loop_follows(shown, store):
    slower = Settings(search=SearchSettings(max_pages_per_source_per_day=50))
    store.loop.save(
        LoopSnapshot(
            status=LoopStatus.RUNNING, started_at=START, heartbeat_at=START, settings=slower
        )
    )
    assert shown()["atlas"]["pages_limit"] == 50


def test_a_site_turned_off_is_left_at_that(shown, turn, store):
    assert turn("atlas", False) == shown()["atlas"]
    assert turn("atlas", False)["enabled"] is False  # twice: it changes nothing
    assert [site["enabled"] for site in shown().values()] == [False, True]
    assert store.controls.waiting() == []


def test_a_site_turned_on_again_is_looked_at_soon(shown, turn, store):
    turn("atlas", True)  # it was already
    assert store.controls.waiting() == []
    turn("atlas", False)
    assert turn("atlas", True)["enabled"] is shown()["atlas"]["enabled"] is True
    assert [control.kind for control in store.controls.waiting()] == ["run_now"]


def test_the_journal_says_what_was_asked_and_how_long_it_took(client, store):
    robots = store.requests.start("atlas", ROBOTS, "https://atlas.example/robots.txt", START)
    store.requests.end(robots, 200, START + timedelta(seconds=2))
    lost = store.requests.start("atlas", LIST, "https://atlas.example/list.xml", START + HOUR)
    store.requests.end(lost, None, START + HOUR + timedelta(seconds=60))
    store.requests.start("zénith", PAGE, "https://zenith.example/1", START + HOUR)
    store.requests.start("atlas", PAGE, "https://atlas.example/1", START + HOUR)
    lines = client.get("/api/sources/atlas/requests").json()
    assert lines[2] == {
        "sent_at": "2026-12-23T09:00:00Z",
        "purpose": "robots",
        "purpose_label": "règles du site",
        "url": "https://atlas.example/robots.txt",
        "status": 200,
        "seconds": 2,
    }
    assert [(line["purpose_label"], line["status"], line["seconds"]) for line in lines] == [
        ("page d'une annonce", None, None),
        ("liste des annonces", None, 60),
        ("règles du site", 200, 2),
    ]


def test_the_journal_has_a_word_for_everything_that_scout_asks(client, store):
    for purpose in RequestPurpose:
        store.requests.start("atlas", purpose, "https://atlas.example/1", START)
    lines = client.get("/api/sources/atlas/requests").json()
    assert len({line["purpose_label"] for line in lines}) == len(RequestPurpose)


def test_the_journal_is_as_long_as_asked(client, store):
    for number in range(60):
        store.requests.start("atlas", PAGE, f"https://atlas.example/{number}", START)

    def ask(**params) -> int:
        return len(client.get("/api/sources/atlas/requests", params=params).json())

    assert (ask(), ask(limit=1), ask(limit=200)) == (50, 1, 60)
    for wrong in (0, 201):
        assert client.get(f"/api/sources/atlas/requests?limit={wrong}").status_code == 422


@pytest.mark.parametrize(
    ("method", "path"), [("PUT", "/api/sources/42"), ("GET", "/api/sources/42/requests")]
)
def test_an_unknown_site_is_said_to_be_so(client, store, method, path):
    body = {"enabled": True} if method == "PUT" else None
    response = client.request(method, path, json=body)
    assert response.status_code == 404
    assert response.json()["message"].startswith("Scout ne connaît pas ce site.")
    assert store.controls.waiting() == []
