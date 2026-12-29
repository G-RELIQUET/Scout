"""Whether Scout tells what is new on the screen, asked from the page « État »."""

from dataclasses import replace

import pytest

from scout.core.errors import NoticeError


@pytest.fixture
def show(client):
    """Stands for ``scout.notify.show``: what it was given, and what it raises if anything."""
    shown: list[str] = []

    def install(error: Exception | None = None) -> list[str]:
        def show(words: str) -> None:
            if error:
                raise error
            shown.append(words)

        client.app.state.tools = replace(client.app.state.tools, show=show)
        return shown

    return install


def ask(client, enabled: bool):
    return client.put("/api/notices", json={"enabled": enabled})


def test_on_then_off(client, store, show):
    shown = show()
    assert client.get("/api/notices").json() == {"enabled": False, "told": None}
    said = ask(client, True).json()
    assert said["enabled"] and said["told"].startswith("Un essai vient de partir.")
    assert shown == ["Scout vous préviendra ici."]
    assert store.notices.wanted_since()
    assert client.get("/api/notices").json()["enabled"] is True
    assert ask(client, False).json() == {"enabled": False, "told": None}
    assert len(shown) == 1 and not store.notices.wanted_since()


def test_a_computer_that_refuses_says_why(client, store, show):
    show(NoticeError("Cet ordinateur ne veut pas."))
    answer = ask(client, True)
    assert answer.status_code >= 400
    assert answer.json()["message"] == "Cet ordinateur ne veut pas."
    assert not store.notices.wanted_since()


def test_the_demonstration_shows_nothing(client, store):
    assert client.get("/api/notices").json() == {"enabled": None, "told": None}
    assert ask(client, True).status_code == 409
    assert not store.notices.wanted_since()
