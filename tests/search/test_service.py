"""The rest of ``service`` is tried with the real program, in ``tests/test_foundation.py``."""

import asyncio
import time
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial
from itertools import pairwise
from pathlib import Path

import httpx2
import pytest

from scout.core.criteria import Between, Commune, Communes, Criterion, Level, OneOf
from scout.core.geo import load_towns
from scout.core.listing import Kind
from scout.core.paths import Home
from scout.core.settings import SearchSettings, Settings
from scout.core.state import Control, ControlKind, LoopSnapshot, LoopStatus, PauseReason, SourceInfo
from scout.core.verdict import Outcome
from scout.search import service
from scout.search.fetch import Web
from scout.search.rules import scope_of
from scout.search.sources import SOURCES
from scout.search.steps import Kit
from scout.store import Store
from tests.fakes import NANTES, START, FakeClock, a_search


def test_a_failure_nobody_waits_for_goes_to_the_log_of_scout(caplog):
    async def work() -> None:
        asyncio.get_running_loop().call_soon(lambda: 1 / 0)
        await asyncio.sleep(0)

    service._run(work())
    (record,) = caplog.records
    assert record.name == "scout.search.service"
    assert record.exc_info[0] is ZeroDivisionError


def test_every_site_that_scout_reads_can_be_told_from_the_others():
    keys = [source.info.key for source in SOURCES]
    assert sorted(keys) == ["citya", "foncia", "iad", "orpi", "safti"]
    for source in SOURCES:
        assert source.info.home.startswith("https://")
        assert source.info.kinds
        assert Kind.OTHER not in source.info.kinds


def test_the_sites_are_asked_at_the_pace_of_the_settings(kit):
    settings = Settings(search=SearchSettings(interval_minutes=45))
    (task,) = service.tasks(settings, kit, SITES, web=None)
    assert (task.name, task.every) == ("sites", timedelta(minutes=45))


# A search that changes


class Site:
    def __init__(self, key: str) -> None:
        self.info = SourceInfo(
            key=key, label=key, home=f"https://{key}.example", kinds=frozenset({Kind.HOUSE})
        )


SITES = (Site("exemple"), Site("autre"))


@pytest.fixture(scope="module")
def towns():
    return load_towns()


@pytest.fixture
def kit(tmp_path, towns) -> Kit:
    store = Store.open(tmp_path / "scout.db")
    store.sources.register(site.info for site in SITES)
    return Kit(store=store, towns=towns, clock=FakeClock(), judge=None)


@pytest.fixture
def judged(monkeypatch) -> list[Kit]:
    """How many times the known listings were judged again."""
    calls = []

    async def judge_again(kit: Kit) -> int:
        calls.append(kit)
        return 0

    monkeypatch.setattr(service, "judge_again", judge_again)
    return calls


def tell(kit: Kit) -> tuple[str, list[ControlKind]]:
    """The answer to « my search has changed », and what is asked of the loop next."""
    handler = service.handlers(kit, SITES)[ControlKind.SEARCH_CHANGED]
    answer = asyncio.run(handler(Control(1, ControlKind.SEARCH_CHANGED, {}, START)))
    return answer, [control.kind for control in kit.store.controls.waiting()]


def looked_everywhere(kit: Kit, *keys: str) -> None:
    asked = scope_of(kit.store.searches.all(active_only=True), kit.towns)
    for key in keys:
        kit.store.sources.surveyed(key, START, listed=100, unplaced=0, coverage=asked)


def paused(kit: Kit, reason: PauseReason) -> None:
    kit.store.loop.save(
        LoopSnapshot(
            status=LoopStatus.PAUSED,
            started_at=START,
            heartbeat_at=START,
            pause_reason=reason,
            resume_at=START + timedelta(hours=2),
        )
    )


@pytest.mark.parametrize("has_spoken", [False, True])
def test_a_first_search_sends_scout_to_the_sites(kit, judged, has_spoken):
    kit.store.searches.save(a_search(), START)
    if has_spoken:
        news = LoopSnapshot(status=LoopStatus.RUNNING, started_at=START, heartbeat_at=START)
        kit.store.loop.save(news)
    answer, asked = tell(kit)
    assert answer.startswith("C'est noté. Scout part chercher")
    assert asked == [ControlKind.RUN_NOW]
    assert judged == [kit]


def test_other_criteria_in_the_same_place_need_no_visit(kit, judged):
    kit.store.searches.save(a_search(), START)
    looked_everywhere(kit, "exemple", "autre")
    answer, asked = tell(kit)
    assert answer.startswith("C'est noté. Scout a revu")
    assert asked == []
    assert judged == [kit]


def test_one_site_that_never_looked_there_is_enough_to_go(kit, judged):
    kit.store.searches.save(a_search(), START)
    looked_everywhere(kit, "exemple")
    assert tell(kit)[1] == [ControlKind.RUN_NOW]


def test_a_site_that_the_user_has_switched_off_does_not_count(kit, judged):
    kit.store.searches.save(a_search(), START)
    looked_everywhere(kit, "exemple")
    kit.store.sources.enable("autre", False)
    assert tell(kit)[1] == []


def test_a_site_that_refuses_is_not_asked_again_at_each_change(kit, judged):
    """No pass would go there before its pause ends: the others would be asked for nothing."""
    kit.store.searches.save(a_search(), START)
    looked_everywhere(kit, "exemple")
    tomorrow = START + timedelta(days=1)
    kit.store.sources.refused("autre", START, tomorrow, "Ce site refuse.")
    assert tell(kit)[1] == []
    assert tell(replace(kit, clock=FakeClock(tomorrow)))[1] == [ControlKind.RUN_NOW]


def test_when_no_site_can_be_visited_scout_says_so(kit, judged):
    kit.store.searches.save(a_search(), START)
    kit.store.sources.enable("exemple", False)
    kit.store.sources.refused("autre", START, START + timedelta(days=1), "Ce site refuse.")
    answer, asked = tell(kit)
    assert "aucun site ne peut être visité pour le moment" in answer
    assert asked == []


def test_without_a_search_scout_has_nothing_to_look_for(kit, judged):
    kit.store.searches.save(replace(a_search(), active=False), START)
    answer, asked = tell(kit)
    assert "Vous n'avez plus de recherche active" in answer
    assert asked == []
    assert judged == [kit], "what was found for it must go"


def test_a_search_that_covers_no_town_is_said_at_once(kit, judged):
    lost = Criterion("excluded_cities", Level.REQUIRED, Communes((NANTES,)))
    kit.store.searches.save(a_search(lost, name="Perdue"), START)
    answer, asked = tell(kit)
    nothing = "La recherche « Perdue » ne couvre aucune commune."
    assert answer.startswith(f"C'est noté, mais Scout ne trouvera rien. {nothing}")
    assert asked == []
    # It doesn't keep the others from being looked for.
    kit.store.searches.save(a_search(), START)
    answer, asked = tell(kit)
    assert answer.startswith("C'est noté. Scout part chercher")
    assert nothing in answer
    assert asked == [ControlKind.RUN_NOW]


def test_a_pause_asked_for_by_the_user_is_respected(kit, judged):
    kit.store.searches.save(a_search(), START)
    paused(kit, PauseReason.USER)
    answer, asked = tell(kit)
    assert answer.endswith("quand vous lui direz de reprendre.")
    assert asked == []


def test_a_pause_for_the_limit_of_claude_only_delays_the_visit(kit, judged):
    kit.store.searches.save(a_search(), START)
    paused(kit, PauseReason.FIVE_HOUR_LIMIT)
    answer, asked = tell(kit)
    assert answer.endswith("dès qu'elle finira.")
    assert asked == [ControlKind.RUN_NOW]


# The parts together, as ``scout run`` has them

FLAT = Path(__file__).parents[1] / "fixtures" / "safti" / "flat.html"
FLATS = "/annonces/achat/appartement/angers-49000/"
PRICES = {"9900001": 215_000, "9900002": 900_000}


class QuickClock:
    """The real time, a hundred times faster: what is done in a thread has its share too."""

    def __init__(self) -> None:
        self._zero = time.perf_counter()

    def now(self) -> datetime:
        return START + timedelta(seconds=(time.perf_counter() - self._zero) * 100)

    async def sleep(self, seconds: float) -> None:
        until = self.now() + timedelta(seconds=seconds)
        while self.now() < until:  # noqa: ASYNC110, Windows wakes up too early
            await asyncio.sleep((until - self.now()).total_seconds() / 100)


class Internet(httpx2.AsyncBaseTransport):
    """Safti sells two flats, and nothing is found on the other sites."""

    def __init__(self, clock: QuickClock) -> None:
        self._clock = clock
        self.asked: list[str] = []
        self.moments: dict[str, list[datetime]] = defaultdict(list)

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        host, path = request.headers["host"], request.url.path
        self.asked.append(path)
        self.moments[host].append(self._clock.now())
        if host != "www.safti.fr" or path == "/robots.txt":
            return httpx2.Response(404)
        if path.startswith("/sitemaps/"):
            kind = path.split(".")[2]
            elsewhere = f"/annonces/achat/{kind}/brest-29200/1"
            paths = [FLATS + name for name in PRICES] if kind == "appartement" else [elsewhere]
            lines = "".join(f"<url><loc>https://{host}{one}</loc></url>" for one in paths)
            return httpx2.Response(200, text=f"<urlset>{lines}</urlset>")
        name = path.removeprefix(FLATS)
        text = FLAT.read_text(encoding="utf-8").replace("9900001", name)
        return httpx2.Response(200, html=text.replace("215000", str(PRICES[name])))


def test_from_a_search_to_its_verdicts(tmp_path, monkeypatch):
    clock, home = QuickClock(), Home(tmp_path)
    internet = Internet(clock)

    async def lookup(name: str) -> list[str]:
        return ["93.184.216.34"]

    monkeypatch.setattr(service, "Web", partial(Web, transport=internet, lookup=lookup))
    home.data.mkdir()
    store = Store.open(home.database)
    search = a_search(
        Criterion("kind", Level.REQUIRED, OneOf(frozenset({"apartment"}))),
        Criterion("cities", Level.REQUIRED, Communes((Commune("49007", "Angers", "49000"),))),
        Criterion("price", Level.REQUIRED, Between(maximum=250_000)),
    )
    search = store.searches.save(search, clock.now())
    settings = Settings(search=SearchSettings(seconds_between_requests=10))

    def ended() -> int:
        return sum(run.finished_at is not None for run in store.runs.latest())

    async def passes(count: int) -> None:
        async with asyncio.timeout(30):
            while ended() < count:  # noqa: ASYNC110, as the dashboard does
                await asyncio.sleep(0.01)

    async def two_passes() -> list[str]:
        loop, web = service.assemble(home, settings, clock, say=print, still_ours=lambda: True)
        running = asyncio.create_task(loop.run())
        await passes(1)
        first = list(internet.asked)
        store.controls.ask(ControlKind.RUN_NOW, clock.now())
        await passes(2)
        loop.request_stop()
        await running
        await web.close()
        return first

    first = asyncio.run(two_passes())
    pages = [path.removeprefix(FLATS) for path in first if path.startswith(FLATS)]
    assert sorted(pages) == sorted(PRICES)
    second = internet.asked[len(first) :]
    assert second
    assert not [path for path in second if path.startswith(FLATS)], "already read"

    known = store.listings.known("safti")
    homes = {name: store.listings.get(known[name].id).property_id for name in PRICES}
    outcomes = {name: store.matches.of(id)[search.id].outcome for name, id in homes.items()}
    assert outcomes == {"9900001": Outcome.KEPT, "9900002": Outcome.DISCARDED}

    assert set(internet.moments) == {source.info.home.split("/")[2] for source in SOURCES}
    for moments in internet.moments.values():
        assert all(after - before >= timedelta(seconds=10) for before, after in pairwise(moments))
