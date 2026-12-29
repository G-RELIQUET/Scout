"""Light or dark: as the computer, or as the user chose, on every page and in every tab."""

import pytest

from tests.browser import plain
from tests.dashboard.pages import served

WHITE, BLACK = "rgb(255, 255, 255)", "rgb(17, 17, 17)"
PAPER = "getComputedStyle(document.body).backgroundColor"
GROUND = "getComputedStyle(document.querySelector('.atlas .leaflet-tile-pane')).filter"
CHOSEN = "document.querySelector('[name=look]:checked').closest('label').textContent"


@pytest.fixture
def computer(page):
    """Sets what the computer looks like."""

    def looks(value: str) -> None:
        colours = {"name": "prefers-color-scheme", "value": value}
        page.ask("Emulation.setEmulatedMedia", features=[colours])

    yield looks
    page.ask("Emulation.setEmulatedMedia", features=[])


@pytest.mark.parametrize(
    ("before", "says", "after"),
    [("dark", "Passer en clair", WHITE), ("light", "Passer en sombre", BLACK)],
)
def test_one_click_changes_every_page(page, store, computer, before, says, after):
    computer(before)
    with served(store) as address:
        base = address.partition("#")[0]
        page.go(address)
        page.wait("document.querySelector('.top .look')")
        assert page.run(PAPER) == (BLACK if before == "dark" else WHITE)
        assert page.run("document.querySelector('.look').ariaLabel") == says
        page.click(".look")
        assert page.run(PAPER) == after
        assert page.run("document.querySelector('.look').ariaLabel") != says
        page.go(base + "suivi")
        assert page.run(PAPER) == after
        page.go(base + "etat")
        page.wait("document.querySelector('[name=look]')")
        assert page.run(CHOSEN) == ("Clair" if after == WHITE else "Sombre")


def test_the_computer_decides_until_someone_does(page, store, computer):
    computer("dark")
    with served(store) as address:
        page.go(address.replace("/#", "/etat#"))
        page.wait("document.querySelector('[name=look]')")
        assert (plain(page.run(CHOSEN)), page.run(PAPER)) == ("Comme l'ordinateur", BLACK)
        computer("light")
        page.wait(f"{PAPER} === '{WHITE}'")
        page.wait("document.querySelector('.look').ariaLabel === 'Passer en sombre'")

        page.run("[...document.querySelectorAll('[name=look]')].at(-1).click()")
        assert page.run(PAPER) == BLACK
        assert page.run("document.querySelector('.look').ariaLabel") == "Passer en clair"
        page.run("document.querySelector('[name=look]').click()")  # the computer again
        assert (plain(page.run(CHOSEN)), page.run(PAPER)) == ("Comme l'ordinateur", WHITE)
        assert page.run("localStorage.getItem('look')") is None


def test_the_other_tabs_follow(page, store, computer):
    computer("light")
    with served(store) as address:
        page.go(address.replace("/#", "/etat#"))
        page.wait("document.querySelector('[name=look]')")
        with page.another_tab():
            computer("light")
            page.go(address.partition("#")[0])
            page.wait("document.querySelector('.look')")
            page.click(".look")
        page.wait(f"{PAPER} === '{BLACK}'")
        page.wait(f"{CHOSEN} === 'Sombre'")
        assert page.run("document.querySelector('.look').ariaLabel") == "Passer en clair"


@pytest.mark.parametrize(("computer_is", "chosen"), [("dark", "light"), ("light", "dark")])
def test_the_ground_of_the_map_follows(page, store, computer, computer_is, chosen):
    computer(computer_is)
    with served(store) as address:
        page.go(address.replace("/#", "/carte#"))
        page.wait("document.querySelector('.atlas .leaflet-tile-pane')")
        assert ("invert" in page.run(GROUND)) is (computer_is == "dark")
        page.click(".look")
        assert ("invert" in page.run(GROUND)) is (chosen == "dark")


def test_another_folder_of_scout_keeps_the_look(page, store):
    """What was left there about other homes goes, but not a taste."""
    with served(store) as address:
        page.go(address.partition("#")[0])
        page.run("localStorage.setItem('scout-key', 'of another folder')")
        page.run("localStorage.setItem('look', 'dark')")
        page.go(address)
        page.wait("localStorage.getItem('scout-key') !== 'of another folder'")
        assert page.run(PAPER) == BLACK
