"""New versions of Scout, as the page « État » shows them."""

from scout.search.steps.updating import GITHUB
from tests.fakes import START


def test_the_user_may_turn_it_off(client, store):
    assert client.get("/api/updates").json() == {"enabled": None}  # the loop never ran
    assert client.put("/api/updates", json={"enabled": False}).status_code == 409
    store.sources.register((), [GITHUB])
    assert client.get("/api/updates").json() == {"enabled": True}
    assert client.put("/api/updates", json={"enabled": False}).json() == {"enabled": False}
    assert not store.sources.get(GITHUB.key).enabled
    assert client.get("/api/updates").json() == {"enabled": False}


def test_it_is_no_public_service_for_the_page_of_the_sources(client, store):
    store.sources.register((), [GITHUB])
    assert client.get("/api/services").json() == []


def test_only_a_version_that_is_not_installed_is_shown(client, store):
    assert client.get("/api/status").json()["newer"] is None
    store.updates.keep("99.0.1", START)
    assert client.get("/api/status").json()["newer"] == "99.0.1"
    store.updates.keep("0.0.1", START)
    assert client.get("/api/status").json()["newer"] is None


def test_turned_off_a_known_version_is_not_shown_any_more(client, store):
    store.sources.register((), [GITHUB])
    store.updates.keep("99.0.1", START)
    client.put("/api/updates", json={"enabled": False})
    assert client.get("/api/status").json()["newer"] is None
    client.put("/api/updates", json={"enabled": True})
    assert client.get("/api/status").json()["newer"] == "99.0.1"
