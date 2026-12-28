"""Scout with the computer, asked from the page « État »."""

from dataclasses import replace

import pytest

from scout.core.autostart import Autostart
from scout.core.paths import Home


@pytest.fixture
def at_start(client, tmp_path) -> Autostart:
    at_start = Autostart(Home(tmp_path / "scout"), "linux", tmp_path / "user")
    client.app.state.tools = replace(client.app.state.tools, autostart=at_start)
    return at_start


def test_on_then_off(client, at_start):
    assert client.get("/api/autostart").json() == {"enabled": False}
    for wanted in (True, False):
        answer = client.put("/api/autostart", json={"enabled": wanted})
        assert (answer.status_code, answer.json()) == (200, {"enabled": wanted})
        assert at_start.is_on() is wanted
        assert client.get("/api/autostart").json() == {"enabled": wanted}


def test_a_computer_that_refuses_says_why(client, at_start, tmp_path):
    (tmp_path / "user").touch()  # a file where a folder is needed
    answer = client.put("/api/autostart", json={"enabled": True})
    assert answer.status_code >= 400
    assert "Cet ordinateur n'a pas laissé Scout" in answer.json()["message"]


def test_the_demonstration_leaves_the_computer_alone(client):
    assert client.get("/api/autostart").json() == {"enabled": None}
    assert client.put("/api/autostart", json={"enabled": True}).status_code == 409


def test_nothing_else_is_understood(client, at_start):
    assert client.put("/api/autostart", json={}).status_code == 422
    assert not at_start.is_on()
