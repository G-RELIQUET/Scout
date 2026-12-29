"""The switches of the page « État », in a real browser: with the computer, and the notices."""

import time

import pytest

from scout.core.autostart import Autostart
from scout.core.paths import Home
from scout.search.steps.updating import GITHUB
from tests.dashboard.pages import served, until
from tests.fakes import START

SWITCH = "[aria-describedby=about-autostart]"
IS_ON = f"document.querySelector('{SWITCH}').checked"
NOTICES = "[aria-describedby=about-notices]"


@pytest.fixture
def at_start(tmp_path) -> Autostart:
    return Autostart(Home(tmp_path / "scout"), "linux", tmp_path / "user")


def see_the_switch(page, address: str) -> None:
    page.go(address.split("/#")[0] + "/etat")
    page.wait_for("Démarrer Scout avec l'ordinateur")  # asked once the rest is drawn


def test_scout_starts_with_the_computer_or_not(page, store, at_start):
    with served(store, autostart=at_start) as address:
        page.go(address)
        page.wait_for("Nouveautés")
        see_the_switch(page, address)
        assert not page.run(IS_ON)
        page.click(SWITCH)
        until(at_start.is_on, "never turned on")
        see_the_switch(page, address)
        assert page.run(IS_ON)
        page.click(SWITCH)
        until(lambda: not at_start.is_on(), "never turned off")


def test_a_refusal_puts_the_switch_back(page, store, at_start, tmp_path):
    with served(store, autostart=at_start) as address:
        page.go(address)
        page.wait_for("Nouveautés")
        see_the_switch(page, address)
        (tmp_path / "user").touch()  # a file where a folder is needed
        page.click(SWITCH)
        page.wait_for("n'a pas laissé Scout", "body")
        assert not page.run(IS_ON)


def test_a_computer_that_says_nothing_is_not_kept_quiet(page, store, at_start, tmp_path):
    (tmp_path / "user").touch()  # a file where a folder is needed
    with served(store, autostart=at_start) as address:
        page.go(address)
        page.wait_for("Nouveautés")
        page.go(address.split("/#")[0] + "/etat")
        page.wait_for("n'a pas laissé Scout")


def test_where_there_is_nothing_to_choose(page, store):
    """The demonstration."""
    with served(store) as address:
        page.go(address)
        page.wait_for("Nouveautés")
        page.go(address.split("/#")[0] + "/etat")
        page.wait_for("Derniers passages")
        time.sleep(0.5)  # asked once the rest is drawn
        assert "avec l'ordinateur" not in page.text("main")


def test_the_notices_are_tried_when_they_are_turned_on(page, store):
    shown: list[str] = []
    with served(store, show=shown.append) as address:
        page.go(address)
        page.wait_for("Nouveautés")
        page.go(address.split("/#")[0] + "/etat")
        page.wait_for("Me prévenir des nouveautés")
        assert "avec l'ordinateur" not in page.text("main")  # one without the other
        page.click(NOTICES)
        page.wait_for("Un essai vient de partir.")
        assert shown == ["Scout vous préviendra ici."]
        assert store.notices.wanted_since()
        page.click(NOTICES)
        until(lambda: not store.notices.wanted_since(), "never turned off")
        assert "Un essai" not in page.text("main")


def test_a_newer_version_is_shown_with_what_to_do(page, store):
    store.sources.register((), [GITHUB])
    store.updates.keep("99.1.0", START)
    with served(store) as address:
        page.go(address)
        page.wait_for("Nouveautés")
        page.go(address.split("/#")[0] + "/etat")
        page.wait_for("La version 99.1.0 de Scout est prête")
        assert "Mets à jour Scout depuis" in page.text("main")
        page.wait_for("Me signaler les nouvelles versions")
        page.click("[aria-describedby=about-updates]")
        until(lambda: not store.sources.get(GITHUB.key).enabled, "never turned off")
