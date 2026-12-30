"""The rest of ``service`` is tried with the real program, in ``tests/test_foundation.py``."""

import asyncio
import re
import time
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from importlib import import_module
from itertools import pairwise
from pathlib import Path
from pkgutil import iter_modules
from typing import Any
from urllib.parse import urlsplit

import httpx2
import pytest

from scout import notify
from scout.brain.read_listing import TASK as READ
from scout.brain.runtime import Account, Reply
from scout.brain.schemas import reading_format
from scout.core.agency import Agency, Standing
from scout.core.criteria import (
    Between,
    Commune,
    Communes,
    Criterion,
    Level,
    NoneOf,
    OneOf,
    Place,
    Present,
    Search,
    Trip,
)
from scout.core.french import about
from scout.core.geo import load_towns
from scout.core.listing import Channel, Kind
from scout.core.mailbox import Mailbox, MailboxStatus
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.paths import Home
from scout.core.public import Said, Service
from scout.core.settings import ClaudeSettings, SearchSettings, Settings
from scout.core.state import (
    Control,
    ControlKind,
    LoopSnapshot,
    LoopStatus,
    PauseReason,
    SourceInfo,
    SourceStatus,
    TaskName,
)
from scout.core.travel import questions
from scout.core.verdict import Outcome, Verdict
from scout.search import local, service
from scout.search.closed import is_closed
from scout.search.fetch import Web
from scout.search.local.generic import Generic
from scout.search.loop import TICK
from scout.search.rules import judge, scope_of
from scout.search.sources import SOURCES
from scout.search.steps import (
    AgencyTour,
    Kit,
    MailboxPass,
    PublicPass,
    Reception,
    collect,
    judge_property,
)
from scout.search.steps.telling import TellingPass
from scout.search.steps.updating import UpdatePass
from scout.store import Store
from tests.brain.fake_claude import usage_report
from tests.fakes import NANTES, START, FakeClock, a_listing, a_search, a_square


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
    assert len(set(keys)) == len({source.info.label for source in SOURCES}) == len(keys)
    assert {"citya", "foncia", "iad", "orpi", "safti"} < set(keys)
    for source in SOURCES:
        assert source.info.key == type(source).__module__.rpartition(".")[2]
        assert source.info.home.startswith("https://")
        assert not is_closed(urlsplit(source.info.home).hostname)
        assert source.info.kinds
        assert Kind.OTHER not in source.info.kinds


def test_every_reader_of_agencies_is_used_and_the_last_one_reads_any_site():
    names = {one.name for one in iter_modules(local.__path__)} - {"base"}  # their contract
    modules = [import_module(f"{local.__name__}.{name}") for name in names]
    written = {
        thing
        for module in modules
        for thing in vars(module).values()
        if hasattr(thing, "knows") and thing.__module__ == module.__name__
    }
    assert {type(reader) for reader in local.READERS} == written
    assert isinstance(local.READERS[-1], Generic)
    assert len({reader.key for reader in local.READERS}) == len(written) > 3


def test_the_sites_are_asked_at_the_pace_of_the_settings(kit):
    settings = Settings(search=SearchSettings(interval_minutes=45))
    sites, *_ = service.tasks(settings, kit, SITES, web=None, reader=None, reception=None)
    assert (sites.name, sites.every, sites.wanted) == ("sites", timedelta(minutes=45), None)


def test_only_the_reading_of_listings_waits_for_claude_and_ends_by_itself(kit):
    """At 80 %, what asks something of the sites is cut at once."""
    tour = AgencyTour(kit, web=None, readers=(), agencies=tuple)
    mailbox = MailboxPass(kit, vault=None, opens=None, every=timedelta(hours=1))
    parts = {"web": None, "reader": None, "reception": Reception(kit)}
    more = {"tour": tour, "mailbox": mailbox, "public": PublicPass(kit, web=None, services=())}
    more["telling"] = TellingPass(kit, pytest.fail)
    more["updating"] = UpdatePass(kit, web=None)
    tasks = service.tasks(Settings(), kit, SITES, **parts, **more)
    names = ["sites", "captures", "reading", "agencies", "mailbox", "public", "notices", "updates"]
    assert [task.name for task in tasks] == names
    assert [task.name for task in tasks if task.needs_claude] == ["reading"]
    assert [task.name for task in tasks if task.wind_down is not None] == ["reading"]
    assert [task.name for task in tasks if task.wanted is None] == ["sites"]
    assert not any(task.wanted() for task in tasks if task.wanted)  # nothing was sent


def test_what_the_user_sends_is_read_at_the_next_beat(kit):
    parts = {"web": None, "reader": None, "reception": Reception(kit)}
    tasks = {task.name: task for task in service.tasks(Settings(), kit, SITES, **parts)}
    kit.store.captures.add(Channel.PASTE, "Maison", START)
    assert tasks["captures"].wanted()
    assert tasks["captures"].every == TICK
    assert tasks["reading"].every <= timedelta(seconds=30)  # when only Claude can read it


def test_a_mailbox_is_tried_as_soon_as_the_user_connects_it(kit):
    mailbox = MailboxPass(kit, vault=None, opens=None, every=timedelta(hours=1))
    assert service.handlers(kit, SITES, mailbox)[ControlKind.TEST_MAILBOX] == mailbox.test
    assert ControlKind.TEST_MAILBOX not in service.handlers(kit, SITES)  # the demonstration


def test_the_mailbox_is_read_at_the_pace_of_the_settings(tmp_path):
    home, clock = Home(tmp_path), FakeClock()
    box = Mailbox(address="mes.alertes@exemple.fr", server="imap.exemple.fr")
    home.data.mkdir()
    store = Store.open(home.database)
    store.mailbox.connect(box, START)
    settings = Settings(search=SearchSettings(mailbox_minutes=45))

    async def is_wanted_after(minutes: int) -> bool:
        loop, web = service.assemble(home, settings, clock, say=print, still_ours=lambda: True)
        await web.close()
        clock.computer_sleeps(timedelta(minutes=minutes))
        (task,) = (one for one in loop._tasks if one.name == TaskName.MAILBOX)
        return task.wanted()

    assert asyncio.run(is_wanted_after(0))
    store.mailbox.failed(box, MailboxStatus.UNREACHABLE, "Cette boîte ne répond pas.", clock.now())
    assert not asyncio.run(is_wanted_after(44))
    assert asyncio.run(is_wanted_after(1))


def test_what_is_new_is_told_on_the_screen(tmp_path):
    home = Home(tmp_path)
    home.data.mkdir()
    Store.open(home.database)

    async def assembled() -> service.Loop:
        loop, web = service.assemble(
            home, Settings(), FakeClock(), say=print, still_ours=lambda: True
        )
        await web.close()
        return loop

    (task,) = (one for one in asyncio.run(assembled())._tasks if one.name == TaskName.NOTICES)
    assert task.run.__self__._show is notify.show
    assert not task.wanted()  # as long as nobody asked for it


def test_each_question_goes_to_the_model_of_the_settings(monkeypatch):
    asked = []

    async def read(brain, sheets, *, model):
        asked.append(("read", brain, sheets, model))

    async def weigh(brain, homes, wishes, *, model):
        asked.append(("weigh", brain, homes, wishes, model))

    async def compare(brain, pairs, *, model):
        asked.append(("compare", brain, pairs, model))

    async def page(brain, text, *, model):
        asked.append(("page", brain, text, model))

    async def cards(brain, texts, *, model):
        asked.append(("cards", brain, texts, model))

    monkeypatch.setattr(service, "read_listings", read)
    monkeypatch.setattr(service, "compare_listings", compare)
    monkeypatch.setattr(service, "weigh_listings", weigh)
    monkeypatch.setattr(service, "read_page", page)
    monkeypatch.setattr(service, "read_cards", cards)
    reader = service.reader("Claude", ClaudeSettings(reading_model="small", scoring_model="large"))
    asyncio.run(reader.read(["sheet"]))
    asyncio.run(reader.compare(["pair"]))
    asyncio.run(reader.weigh(["home"], ["au calme"]))
    asyncio.run(reader.page("text"))
    asyncio.run(reader.cards(["card"]))
    assert asked == [
        ("read", "Claude", ["sheet"], "small"),
        ("compare", "Claude", ["pair"], "small"),
        ("weigh", "Claude", ["home"], ["au calme"], "large"),
        ("page", "Claude", "text", "small"),
        ("cards", "Claude", ["card"], "small"),
    ]


def test_each_start_gives_claude_one_more_try(tmp_path):
    """It had no answer for this listing: Scout may have been updated since."""
    home = Home(tmp_path)
    home.data.mkdir()
    store = Store.open(home.database)
    search = store.searches.save(a_search(), START)
    found = store.listings.save(a_listing(), START, whole_page=True).listing
    store.matches.save(search.id, {found.property_id: Verdict(Outcome.KEPT, ())}, START)
    while store.listings.unread(1):
        store.listings.not_read([found.id])

    async def start() -> None:
        _, web = service.assemble(home, Settings(), FakeClock(), say=print, still_ours=lambda: True)
        await web.close()

    asyncio.run(start())
    assert [one.id for one in store.listings.unread(1)] == [found.id]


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
    return Kit(store=store, towns=towns, clock=FakeClock(), judge=None, compare=None)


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
    asked = scope_of(kit.store.searches.all(active_only=True), kit.towns, {})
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
    assert answer.startswith("C'est noté. Scout part chercher"), "to the local agencies"
    assert asked == [], "they have a pace of their own"
    kit.store.agencies.want(False)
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


WORK = Trip("Travail", Place("Nantes", 47.2382, -1.5603), minutes=30, level=Level.REQUIRED)
NO_TOWN = Criterion("cities", Level.IGNORED, Communes((NANTES,)))
BY_TRIP = replace(a_search(NO_TOWN, name="Près du travail"), trips=(WORK,))
"""Nothing but a trip says where to look."""


@pytest.fixture
def trips(kit) -> SourceInfo:
    info = SourceInfo(
        key=Service.TRIPS, label="Trajets", home="https://ign.example", kinds=frozenset()
    )
    kit.store.sources.register([site.info for site in SITES], [info])
    return info


def test_a_search_that_waits_for_its_trips_says_that_it_will_begin(kit, judged, trips):
    kit.store.searches.save(BY_TRIP, START)
    waits = "La recherche « Près du travail » attend ses temps de trajet"
    answer, asked = tell(kit)
    assert answer == (
        f"C'est noté. {waits}, que l'IGN calcule. Scout ira voir les sites dès qu'il les aura."
    )
    assert asked == []
    closed = "Ce service est fermé pour le moment. Scout réessaiera tout seul."
    kit.store.sources.failed(Service.TRIPS, START, SourceStatus.UNREACHABLE, closed)
    answer, _ = tell(kit)
    assert answer == f"C'est noté. {waits}. {about('Trajets', closed)}"
    kit.store.searches.save(a_search(), START)  # it keeps no other from being looked for
    answer, asked = tell(kit)
    assert answer.startswith("C'est noté. Scout part chercher")
    assert waits in answer
    assert asked == [ControlKind.RUN_NOW]


def test_a_search_whose_trips_will_never_come_says_what_to_do(kit, judged, trips):
    beside = replace(WORK, name="Famille", to=Place("Mer", 47.0, -3.0), level=Level.WISHED)
    kit.store.searches.save(replace(BY_TRIP, trips=(beside, WORK)), START)
    nothing = "C'est noté, mais Scout ne trouvera rien. La recherche « Près du travail » attend"

    def no_road(trip: Trip) -> None:
        said = {questions(trip)[45]: Said(problem="Aucune route ici.")}
        kit.store.public.keep(Service.TRIPS, said, START)

    no_road(beside)
    assert "Aucune route" not in tell(kit)[0], "nothing waits for this one"
    no_road(WORK)
    assert tell(kit)[0] == f"{nothing} ses temps de trajet. « Travail » : aucune route ici."
    kit.store.sources.enable(Service.TRIPS, False)
    answer, asked = tell(kit)
    assert answer.startswith(f"{nothing} ses temps de trajet, et vous les avez coupés dans")
    assert asked == []


def test_a_trip_that_will_never_be_known_is_told_even_when_the_others_are(kit, judged, trips):
    """Every home would be « à vérifier », and nobody would know why."""
    beside = replace(WORK, name="Famille", to=Place("Île inventée", 47.15, -2.1))
    kit.store.searches.save(replace(BY_TRIP, trips=(WORK, beside)), START)
    drawn = {
        one: Said(answer=[list(point) for point in a_square(WORK.to, 0.01 * minutes).points])
        for minutes, one in questions(WORK).items()
    }
    kit.store.public.keep(Service.TRIPS, drawn, START)
    assert tell(kit)[0].endswith("les annonces qui répondent à vos critères.")
    said = {questions(beside)[30]: Said(problem="Aucune route ici.")}
    kit.store.public.keep(Service.TRIPS, said, START)
    told = (
        "La recherche « Près du travail » ne peut pas vérifier un trajet. « Famille » : aucune"
        " route ici."
    )
    assert tell(kit)[0].endswith(told)
    report = asyncio.run(collect(kit, [], None))
    assert report.errors == (told,)


def test_an_address_leaves_with_the_last_search_that_names_it(kit, judged, trips):
    search = kit.store.searches.save(BY_TRIP, START)
    said = {one: Said(problem="Aucune route ici.") for one in questions(WORK).values()}
    kit.store.public.keep(Service.TRIPS, said, START)
    tell(kit)
    assert kit.store.public.asked(Service.TRIPS).keys() == said.keys()
    kit.store.searches.save(replace(a_search(), id=search.id), START)
    tell(kit)
    assert kit.store.public.asked(Service.TRIPS) == {}


def test_homes_taken_apart_are_judged_at_once_each_on_what_it_says(kit):
    """Only one of the two listings has the garden that this search asks for."""
    search = kit.store.searches.save(
        a_search(Criterion("garden", Level.REQUIRED, Present())), START
    )
    kit = replace(kit, judge=judge)
    names = {"with": {"garden": True}, "without": {"garden": False}}
    one, other = (
        kit.store.listings.save(
            a_listing(options={"external_id": name}, **facts), START, whole_page=True
        ).listing
        for name, facts in names.items()
    )
    kit.store.homes.settle(one, other, Comparison(Likeness.SAME), Judge.RULES, START)
    judge_property(kit, one.property_id)
    alone = kit.store.homes.separate(other.id, one.property_id, START)

    def outcomes() -> list[Outcome]:
        return [kit.store.matches.of(home)[search.id].outcome for home in (one.property_id, alone)]

    before, same = outcomes()
    assert before is same is not Outcome.DISCARDED
    handler = service.handlers(kit, SITES)[ControlKind.HOMES_CHANGED]
    homes = {"homes": [one.property_id, alone]}
    answer = asyncio.run(handler(Control(1, ControlKind.HOMES_CHANGED, homes, START)))
    assert answer.startswith("C'est noté.")
    assert outcomes() == [before, Outcome.DISCARDED]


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
SETTINGS = Settings(search=SearchSettings(seconds_between_requests=10))


@dataclass(frozen=True)
class Flat:
    price: int = 215_000
    says: str = "Copropriété de 24 lots."


def flats_in_angers(*criteria: Criterion, **options: Any) -> Search:
    return a_search(
        Criterion("kind", Level.REQUIRED, OneOf(frozenset({"apartment"}))),
        Criterion("cities", Level.REQUIRED, Communes((Commune("49007", "Angers", "49000"),))),
        Criterion("price", Level.REQUIRED, Between(maximum=250_000)),
        *criteria,
        **options,
    )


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
    """Safti sells these flats, and nothing is found on the other sites, but these ``pages``."""

    def __init__(
        self, clock: QuickClock, flats: Mapping[str, Flat], pages: Mapping[str, str]
    ) -> None:
        self._clock = clock
        self._flats = flats
        self._pages = pages
        self.asked: list[str] = []
        self.moments: dict[str, list[datetime]] = defaultdict(list)

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        host, path = request.headers["host"], request.url.path
        self.asked.append(path)
        self.moments[host].append(self._clock.now())
        if (page := self._pages.get(f"{host}{path}")) is not None:
            return httpx2.Response(200, html=page)
        if host != "www.safti.fr" or path == "/robots.txt":
            return httpx2.Response(404)
        if path.startswith("/sitemaps/"):
            kind = path.split(".")[2]
            elsewhere = f"/annonces/achat/{kind}/brest-29200/1"
            paths = [FLATS + name for name in self._flats] if kind == "appartement" else [elsewhere]
            lines = "".join(f"<url><loc>https://{host}{one}</loc></url>" for one in paths)
            return httpx2.Response(200, text=f"<urlset>{lines}</urlset>")
        name = path.removeprefix(FLATS)
        flat, page = self._flats[name], FLAT.read_text(encoding="utf-8")
        for old, new in (
            ("9900001", name),
            ("215000", str(flat.price)),
            ("Copropriété de 24 lots.", flat.says),
        ):
            page = page.replace(old, new)
        return httpx2.Response(200, html=page)


class Running:
    """``scout run`` on a folder of its own, a hundred times faster."""

    def __init__(
        self, folder: Path, search: Search, flats: Mapping[str, Flat], pages: Mapping[str, str]
    ) -> None:
        self.clock = QuickClock()
        self.internet = Internet(self.clock, flats, pages)
        self._home = Home(folder)
        self._home.data.mkdir()
        self.store = Store.open(self._home.database)
        self.search = self.store.searches.save(search, self.clock.now())

    def live(self, script: Callable[[], Awaitable[None]]) -> None:
        """From the start of the loop to its end, once ``script`` is over."""

        async def scenario() -> None:
            loop, web = service.assemble(
                self._home, SETTINGS, self.clock, say=print, still_ours=lambda: True
            )
            running = asyncio.create_task(loop.run())
            await script()
            loop.request_stop()
            await running
            await web.close()

        asyncio.run(scenario())

    async def until(self, ready: Callable[[], object]) -> None:
        async with asyncio.timeout(30):
            while not ready():  # noqa: ASYNC110, as the dashboard does
                await asyncio.sleep(0.01)

    def ended(self, task: TaskName) -> int:
        runs = self.store.runs.latest(100, task)
        return sum(run.finished_at is not None for run in runs)

    def outcomes(self, source: str = "safti") -> dict[str, Outcome]:
        """Of what is for sale there."""
        return {
            name: self.store.matches.of(found.property_id)[self.search.id].outcome
            for name, found in self.found(source).items()
            if found.withdrawn_at is None
        }

    def found(self, source: str = "safti") -> dict[str, Any]:
        known = self.store.listings.known(source)
        return {name: self.store.listings.get(one.id) for name, one in known.items()}


@pytest.fixture
def scout_run(tmp_path, monkeypatch) -> Callable[..., Running]:
    def start(
        search: Search,
        flats: Mapping[str, Flat],
        pages: Mapping[str, str] | None = None,
        agencies: tuple[Agency, ...] = (),
    ) -> Running:
        running = Running(tmp_path, search, flats, pages or {})

        async def lookup(name: str) -> list[str]:
            return ["93.184.216.34"]

        web = partial(Web, transport=running.internet, lookup=lookup)
        monkeypatch.setattr(service, "Web", web)
        monkeypatch.setattr(service, "load_agencies", lambda: agencies)
        return running

    return start


NOT_SITES = {  # a newer Scout, the past sales, the risks
    "api.github.com",
    "www.data.gouv.fr",
    "tabular-api.data.gouv.fr",
    "www.georisques.gouv.fr",
}


def test_from_a_search_to_its_verdicts(scout_run):
    flats = {"9900001": Flat(), "9900002": Flat(price=900_000)}
    scout = scout_run(flats_in_angers(), flats)
    asked, first = scout.internet.asked, []

    async def two_passes() -> None:
        await scout.until(lambda: scout.ended(TaskName.SITES) == 1)
        first.extend(asked)
        scout.store.controls.ask(ControlKind.RUN_NOW, scout.clock.now())
        await scout.until(lambda: scout.ended(TaskName.SITES) == 2)

    scout.live(two_passes)
    pages = [path.removeprefix(FLATS) for path in first if path.startswith(FLATS)]
    assert sorted(pages) == sorted(flats)
    second = asked[len(first) :]
    assert second
    assert not [path for path in second if path.startswith(FLATS)], "already read"
    assert scout.outcomes() == {"9900001": Outcome.KEPT, "9900002": Outcome.DISCARDED}

    moments = scout.internet.moments
    sites = {source.info.home.split("/")[2] for source in SOURCES}
    assert sites <= set(moments) <= sites | NOT_SITES, "the last ones, if there was time for them"
    for site in sites:
        ours = moments[site]
        assert all(after - before >= timedelta(seconds=10) for before, after in pairwise(ours))


LAKE = "www.agence-du-lac.example"
AGENCY = Agency(
    site="agence-du-lac.example",
    name="Agence du Lac",
    home=f"https://{LAKE}/",
    offices=((47.47, -0.55),),
)
ITS_NOTICE = """
    <h1>Mentions légales</h1><p>Éditeur : Agence du Lac, SARL au capital de 8 000 €, 1 quai du
    Lac, 49000 Angers. RCS Angers 000 000 000.</p><p>Directeur de la publication : le gérant.</p>
    <p>Hébergeur : Exemple Hébergement, à Lyon.</p>
"""


def its_page(content: str) -> str:
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">
<title>Agence du Lac</title>
        </head><body><nav><a href="/">Accueil</a> <a href="/a-vendre">Nos biens à vendre</a></nav>
        <main>{content}</main><footer><a href="/mentions-legales">Mentions légales</a></footer>
        </body></html>"""


def its_flat(price: int, area: int, says: str = "") -> str:
    return its_page(f"""<h1>Appartement 3 pièces à Angers</h1><p>{price} €</p>{says}
        <h2>Description</h2><p>À deux pas du lac de Maine, cet appartement traversant profite d'un
        séjour lumineux, d'une cuisine séparée et de deux chambres au calme sur le jardin de la
        copropriété. Cave et place de parking complètent ce bien rare dans le quartier.</p>
        <ul><li>Surface habitable : {area} m²</li><li>Pièces : 3</li><li>Chambres : 2</li>
        <li>Ville : Angers (49000)</li></ul>""")


def test_an_agency_of_the_neighbourhood_is_found_read_and_followed(scout_run):
    """Nobody told Scout how this site is made, nor that it exists, but the directory."""
    flats = {
        "101": its_flat(215_000, 62),
        "102": its_flat(900_000, 140),
        "103": its_flat(198_000, 58, says="<p><strong>Vendu</strong></p>"),
        "104": its_flat(232_000, 71),
    }
    links = "".join(
        f'<article><a href="/annonces/appartement-angers-{name}">Appartement 3 pièces</a></article>'
        for name in flats
    )
    pages = {
        "/": its_page("<h1>Votre agence à Angers</h1>"),
        "/mentions-legales": its_page(ITS_NOTICE),
        "/a-vendre": its_page(f"<h1>Nos biens à vendre</h1>{links}"),
    }
    pages |= {f"/annonces/appartement-angers-{name}": page for name, page in flats.items()}
    scout = scout_run(
        flats_in_angers(), {}, {f"{LAKE}{path}": page for path, page in pages.items()}, (AGENCY,)
    )

    async def one_tour() -> None:
        await scout.until(lambda: scout.ended(TaskName.AGENCIES))

    scout.live(one_tour)
    known = scout.store.agencies.get(AGENCY.site)
    assert (known.look.standing, known.look.reader, known.town) == (
        Standing.READ,
        "generic",
        "Angers",
    )
    assert known.look.notice == f"https://{LAKE}/mentions-legales"
    kept = {"101": Outcome.KEPT, "102": Outcome.DISCARDED, "104": Outcome.KEPT}
    assert scout.outcomes(AGENCY.site) == kept, "what is sold is not shown"
    first = scout.found(AGENCY.site)["101"].known
    assert (first.price, first.living_area, first.city, first.rooms) == (215_000, 62, "Angers", 3)

    moments = scout.internet.moments[LAKE]
    assert all(after - before >= timedelta(seconds=10) for before, after in pairwise(moments))


class Reader:
    """A Claude that finds the life annuities, and a park everywhere. Answers when told to."""

    def __init__(self) -> None:
        self.questions: list[tuple[str, list[str]]] = []  # a kind, then the lots it is about
        self.may_answer = asyncio.Event()

    async def account(self) -> Account:
        return Account(signed_in=True, plan="max")

    async def usage(self) -> dict[str, Any]:
        return usage_report(10)

    async def ask(
        self, prompt: str, *, schema: Mapping[str, Any], model: str, **others: Any
    ) -> Reply:
        shown = re.findall(r"^=== Annonce \d+ \(\w+\) ===$(.+?)^=== Fin", prompt, re.M | re.S)
        lots = [re.search(r"Lot (\d+)", text)[1] for text in shown]
        reads = schema == reading_format()
        self.questions.append((READ if reads else "weigh", lots))
        await self.may_answer.wait()
        answer = [
            {"number": number, **(self._facts(text) if reads else self._opinion())}
            for number, text in enumerate(shown, 1)
        ]
        return Reply({"listings": answer}, model, 1_000, 100, 1)

    def _facts(self, text: str) -> dict[str, Any]:
        annuity = {"value": ["life_annuity"], "quote": "Vendu en viager occupé"}
        return {"facts": {"sale_forms": annuity} if "viager" in text else {}}

    def _opinion(self) -> dict[str, Any]:
        park = {"wish": 1, "finding": "met", "quote": "s'ouvre sur un parc"}
        return {"wishes": [park], "summary": "Au dernier étage, face à un parc."}


def test_the_limits_chosen_in_the_dashboard_stop_the_loop_and_let_it_go(scout_run, monkeypatch):
    """The gauge says 10 %. The user stops Scout there, then leaves it more."""
    scout, claude = scout_run(flats_in_angers(), {"9900001": Flat(says="Lot 1.")}), Reader()
    store = scout.store
    claude.may_answer.set()
    monkeypatch.setattr(service, "Claude", lambda folder, *, seen: claude)
    store.limits.choose(five_hour_max_percent=10, weekly_max_percent=None)

    def pauses() -> bool:
        said = store.loop.read()
        return said is not None and said.pause_reason is PauseReason.FIVE_HOUR_LIMIT

    async def script() -> None:
        await scout.until(pauses)
        assert store.loop.read().stops_at == 10
        assert not claude.questions
        store.limits.choose(five_hour_max_percent=95, weekly_max_percent=None)
        store.controls.ask(ControlKind.LIMITS_CHANGED, scout.clock.now())
        await scout.until(lambda: claude.questions)

    scout.live(script)


def test_a_life_annuity_is_discarded_and_a_pause_midway_loses_nothing(
    scout_run, monkeypatch, tmp_path
):
    """Twelve flats, so several questions, and the user asks for a pause in the middle of one."""
    names = [str(9900001 + place) for place in range(12)]
    annuity, *others = names
    flats = {name: Flat(says=f"Lot {name}.") for name in others}
    flats[annuity] = Flat(says=f"Vendu en viager occupé. Lot {annuity}.")
    refused = Criterion("sale_forms", Level.REQUIRED, NoneOf(frozenset({"life_annuity"})))
    scout = scout_run(flats_in_angers(refused, wishes=("vue sur un parc",)), flats)
    store, claude = scout.store, Reader()
    questions = claude.questions
    kept: list[Path] = []
    monkeypatch.setattr(service, "Claude", lambda folder, *, seen: kept.append(seen) or claude)
    midway: list[str] = []

    def unread() -> set[str]:
        return {listing.external_id for listing in store.listings.unread(100)}

    async def script() -> None:
        # Held until every page is open: the question after this one is about many flats.
        await scout.until(lambda: scout.ended(TaskName.SITES) == 1 and questions)
        claude.may_answer.set()
        await scout.until(lambda: questions[-1][0] != READ)
        claude.may_answer.clear()
        await scout.until(lambda: questions[-1][0] == READ)
        midway.extend(questions[-1][1])
        store.controls.ask(ControlKind.PAUSE, scout.clock.now())
        await scout.until(lambda: store.loop.read().pause_reason is PauseReason.USER)
        asked = len(questions)
        claude.may_answer.set()
        await scout.until(lambda: scout.ended(TaskName.READING) == 1)
        await scout.clock.sleep(180)
        assert len(questions) == asked, "nothing is asked during a pause"
        assert unread(), "the pause came before the end"
        assert unread().isdisjoint(midway), "the answer in progress was kept"
        store.controls.ask(ControlKind.RESUME, scout.clock.now())
        await scout.until(lambda: not (unread() or store.matches.unweighed(scout.search.id, 1)))

    scout.live(script)
    assert kept == [Home(tmp_path).claude]
    assert len(midway) > 1
    lots = {kind: Counter() for kind, _ in questions}
    for kind, asked in questions:
        lots[kind].update(asked)
    assert lots[READ] == Counter(names), "each one read, and once"
    assert lots["weigh"] == Counter(others), "nothing is asked about a discarded one"

    right = dict.fromkeys(others, Outcome.KEPT)
    assert scout.outcomes() == right | {annuity: Outcome.DISCARDED}
    found, verdicts = scout.found(), store.matches
    discarded = verdicts.of(found[annuity].property_id)[scout.search.id]
    (because,) = [one for one in discarded.judgments if one.key == "sale_forms"]
    assert (because.quote, discarded.score) == ("Vendu en viager occupé", None)
    good = verdicts.of(found[others[0]].property_id)[scout.search.id]
    assert (good.score, good.summary) == (100, "Au dernier étage, face à un parc.")
