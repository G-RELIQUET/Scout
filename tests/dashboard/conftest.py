"""The pages in a real browser: the browser itself, and a database to serve."""

from collections.abc import Iterator

import pytest

from scout.store import Store
from tests.browser import Browser, find
from tests.dashboard.pages import at_work
from tests.fakes import START, a_search


@pytest.fixture(scope="module")
def browser(tmp_path_factory) -> Iterator[Browser]:
    program = find()
    if program is None:
        pytest.skip("needs Chrome, Chromium or Edge, on macOS or Linux")
    try:
        browser = Browser(program, tmp_path_factory.mktemp("browser"))
    except TimeoutError:
        pytest.skip("the browser does not start on this computer")
    yield browser
    browser.close()


@pytest.fixture
def page(browser) -> Browser:
    browser.leave()
    browser.said.clear()
    browser.asked.clear()
    browser.size(1280)
    # Whatever this computer is set to: a Mac may be asked to « reduce motion ».
    moving = {"name": "prefers-reduced-motion", "value": "no-preference"}
    browser.ask("Emulation.setEmulatedMedia", features=[moving])
    return browser


@pytest.fixture
def store(tmp_path) -> Store:
    """A search, and a loop at work."""
    store = Store.open(tmp_path / "scout.db")
    store.searches.save(a_search(), START)
    at_work(store)
    return store
