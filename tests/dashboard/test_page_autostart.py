"""« Démarrer Scout avec l'ordinateur », on the page « État », in a real browser."""

import time

import pytest

from scout.core.autostart import Autostart
from scout.core.paths import Home
from tests.dashboard.pages import served, until

SWITCH = ".with-computer [role=switch]"
IS_ON = f"document.querySelector('{SWITCH}').checked"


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
