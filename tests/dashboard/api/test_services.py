"""The public services: what each one is for, what it sees, and how to turn it off."""

from datetime import timedelta

import pytest

from scout.core.public import Service
from scout.core.state import RequestPurpose, SourceInfo, SourceStatus
from tests.fakes import START

IN_A_WEEK = START + timedelta(days=7)


@pytest.fixture
def known(store) -> None:
    """The base as this version of Scout leaves it: a network, and each service."""

    def site(key: str) -> SourceInfo:
        return SourceInfo(
            key=key, label=f"Site {key}", home=f"https://{key}.example", kinds=frozenset()
        )

    services = [site(key) for key in (*Service, "sales-files")]
    store.sources.register([site("atlas")], services)


@pytest.fixture
def shown(client):
    return lambda: {one["key"]: one for one in client.get("/api/services").json()}


def test_before_the_first_run_there_is_none(client):
    assert client.get("/api/services").json() == []
    response = client.put("/api/services/trips", json={"enabled": False})
    assert response.status_code == 404
    assert "Relancez-le" in response.json()["message"]


def test_each_one_says_what_it_is_for_and_what_it_sees(known, client):
    found = client.get("/api/services").json()
    assert [one["name"] for one in found] == ["Trajets", "Ventes passées", "Risques"]
    assert found[0] == {
        "key": "trips",
        "name": "Trajets",
        "use": "Le temps pour venir de chaque bien aux adresses qui comptent pour vous.",
        "sees": "L'IGN voit ces adresses, sans leur nom. Quand une carte s'affiche, sur une fiche"
        " par exemple, il en voit aussi la zone.",
        "enabled": True,
        "status": "new",
        "problem": None,
        "paused_until": None,
        "tried_at": None,
    }
    assert all(one["use"].endswith(".") and one["sees"].endswith(".") for one in found)


def test_one_is_turned_off_alone_then_on_again(known, client, store, shown):
    for wanted in (False, True):
        response = client.put("/api/services/risks", json={"enabled": wanted})
        assert response.status_code == 200, response.text
        assert response.json() == shown()["risks"]
        assert shown()["risks"]["enabled"] is wanted
        assert shown()["trips"]["enabled"] and shown()["sales"]["enabled"]
    # The loop looks by itself at what there is to ask: no site is to be visited for that.
    assert store.controls.waiting() == []


def test_a_service_in_trouble_says_so(known, store, shown):
    store.sources.refused(Service.SALES, START, IN_A_WEEK, "Refus.")
    found = shown()["sales"]
    assert (found["status"], found["problem"]) == (SourceStatus.PAUSED, "Refus.")
    assert found["paused_until"].startswith("2026-12-30")


@pytest.mark.parametrize("key", ["atlas", "sales-files", "castles"])
def test_nothing_else_is_a_service(known, client, key):
    assert client.put(f"/api/services/{key}", json={"enabled": False}).status_code == 422


def test_the_networks_do_not_hold_them(known, client):
    assert [one["key"] for one in client.get("/api/sources").json()] == ["atlas"]


def test_the_journal_says_what_each_was_asked(known, client, store):
    for purpose in (RequestPurpose.ROBOTS, RequestPurpose.PAGE):
        store.requests.start("trips", purpose, "https://trips.example/isochrone?point=1,2", START)
    lines = client.get("/api/sources/trips/requests").json()
    assert {line["purpose_label"] for line in lines} == {"règles du site", "question posée"}
