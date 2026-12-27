"""The API on a real database. Around it, all is invented: the time, the loop and the web."""

import itertools
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scout.core.criteria import Level
from scout.core.geo import load_towns
from scout.core.listing import Fact
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.settings import ClaudeSettings, SearchSettings, Settings
from scout.core.verdict import Finding, Judgment, Outcome, Verdict
from scout.dashboard.api import install
from scout.dashboard.api.tools import Tools
from scout.store import Store
from tests.fakes import START, FakeBrain, FakeClock, FakeVault, a_listing, a_search

SETTINGS = Settings(
    claude=ClaudeSettings(five_hour_max_percent=70, weekly_max_percent=60),
    search=SearchSettings(max_pages_per_source_per_day=200),
)
"""Of ``scout.yaml``. None is a usual value: a test sees where the one shown comes from."""

KEPT = Verdict(
    Outcome.KEPT, (Judgment("price", Level.REQUIRED, Finding.MET, "300 000 € sur 350 000 €"),)
)


def _nowhere(request: httpx2.Request) -> httpx2.Response:
    pytest.fail(f"nothing here should ask {request.url.host}")


@dataclass
class Outside:
    """What the API asks around it. A test changes the answers."""

    loop_runs: bool = False
    web: Callable[[httpx2.Request], httpx2.Response] = _nowhere
    brain: FakeBrain = field(default_factory=FakeBrain)
    vault: FakeVault = field(default_factory=FakeVault)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(START)


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.open(tmp_path / "scout.db")


@pytest.fixture
def outside() -> Outside:
    return Outside()


@pytest.fixture
def client(store, clock, outside) -> Iterator[TestClient]:
    app = FastAPI()
    transport = httpx2.MockTransport(lambda request: outside.web(request))
    # The least careful of clients: what a route needs, it has to ask for.
    with httpx2.Client(transport=transport, follow_redirects=True, timeout=None) as web:
        tools = Tools(
            store=store,
            clock=clock,
            towns=load_towns(),
            settings=SETTINGS,
            loop_is_running=lambda: outside.loop_runs,
            web=web,
            brain=outside.brain,
            vault=outside.vault,
        )
        install(app, tools)
        with TestClient(app) as client:
            yield client


@pytest.fixture
def search_id(store) -> int:
    return store.searches.save(a_search(), START).id


@pytest.fixture
def add(store, clock, search_id) -> Callable[..., int]:
    """Save an invented property and what the search says of it. Returns its id.

    With the ``external_id`` of an earlier one in ``options``, it is that one again.
    """
    names = itertools.count(1)

    def save(
        *texts: Fact,
        verdict: Verdict | None = KEPT,
        stock: bool = False,
        opened: bool = True,
        options: dict[str, Any] | None = None,
        **fields: Any,
    ) -> int:
        draft = a_listing(
            *texts, options={"external_id": f"A{next(names)}"} | (options or {}), **fields
        )
        saved = store.listings.save(draft, clock.now(), starting_stock=stock, whole_page=opened)
        home = saved.listing.property_id
        store.matches.save(search_id, {home: verdict}, clock.now())
        return home

    return save


@pytest.fixture
def read_by_claude(store, clock) -> Callable[[int], None]:
    """Claude has read the descriptions of a property, and found nothing to add."""

    def read(home: int) -> None:
        for listing in store.board.estate(home).listings:
            store.listings.read(listing, [], clock.now())

    return read


@pytest.fixture
def join(store, clock) -> Callable[..., None]:
    """The listing of the second property is found to be about the home of the first one."""

    def together(first: int, second: int, judge: Judge = Judge.RULES, *reasons: str) -> None:
        one, other = (store.board.estate(home).listings[0] for home in (first, second))
        found = Comparison(Likeness.SAME, reasons)
        assert store.homes.settle(one, other, found, judge, clock.now()) == {first}

    return together
