"""When the user is told, how often, and in which words."""

import asyncio
import threading
from datetime import UTC, datetime, timedelta

import pytest

from scout.core.criteria import Between, Criterion, Level
from scout.core.errors import NoticeError
from scout.search.local.netty import Netty
from scout.search.steps.captures import CapturePass, Reception
from scout.search.steps.judging import _judge_batch
from scout.search.steps.telling import TellingPass, sentence
from scout.store.notices import News
from tests.fakes import START
from tests.search.steps.test_captures import leave

MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)


@pytest.fixture
def shown() -> list[str]:
    return []


@pytest.fixture
def telling(world, shown) -> TellingPass:
    world.store.notices.enable(True, START - HOUR)
    return TellingPass(world.kit, shown.append, UTC)


@pytest.fixture
def nobody_reads(world, monkeypatch) -> None:
    """Claude has nothing left to read."""
    monkeypatch.setattr(type(world.store), "waits_for_claude", lambda self: False)


@pytest.fixture
def claude_is_away(world, monkeypatch) -> None:
    """There is something to read, and it stays."""
    monkeypatch.setattr(type(world.store), "waits_for_claude", lambda self: True)


def arrive(world, *names: str) -> None:
    """The first survey of the site is behind it: what comes now is new."""
    world.collect()
    world.sites[0].sell(*names)
    world.collect(after=HOUR)


def tell(telling) -> tuple[str, ...]:
    return asyncio.run(telling.run()).errors if telling.wanted() else ("nothing to say",)


def test_new_homes_are_told_together_and_once(world, telling, shown, nobody_reads):
    assert not telling.wanted()
    arrive(world, "A1", "A2")
    assert tell(telling) == ()
    assert shown == ["2 nouveaux biens à trier."]
    assert not telling.wanted()


def test_half_an_hour_between_two_notices(world, telling, shown, nobody_reads):
    arrive(world, "A1")
    tell(telling)
    world.sites[0].sell("A2")
    world.collect(after=10 * MINUTE)
    assert not telling.wanted()
    world.clock.computer_sleeps(20 * MINUTE)
    assert tell(telling) == ()
    assert shown == ["1 nouveau bien à trier."] * 2


def test_a_clock_set_back_does_not_silence_scout(world, telling, nobody_reads):
    arrive(world, "A1")
    world.store.notices.refused(world.clock.now() + timedelta(days=300))
    assert telling.wanted()


@pytest.mark.parametrize(
    ("hour", "told"), [(3, False), (7, False), (8, True), (21, True), (22, False)]
)
def test_nobody_is_woken_up(world, telling, nobody_reads, monkeypatch, hour, told):
    arrive(world, "A1")
    then = datetime(2026, 12, 25, hour, 59, tzinfo=UTC)
    monkeypatch.setattr(world.clock, "now", lambda: then)
    assert telling.wanted() is told


def test_claude_reads_first_but_not_for_ever(world, telling, claude_is_away):
    """He may say that the home is no good. He may also be away for days."""
    arrive(world, "A1")
    assert not telling.wanted()
    world.clock.computer_sleeps(59 * MINUTE)
    assert not telling.wanted()
    world.clock.computer_sleeps(MINUTE)
    assert telling.wanted()


def test_each_home_waits_for_claude_by_itself(world, telling, shown, claude_is_away):
    arrive(world, "A1")
    world.sites[0].sell("A2")
    world.collect(after=59 * MINUTE)
    world.clock.computer_sleeps(MINUTE)
    assert tell(telling) == ()
    assert shown == ["1 nouveau bien à trier."]
    world.clock.computer_sleeps(HOUR)
    assert tell(telling) == ()
    assert shown == ["1 nouveau bien à trier."] * 2


def test_an_old_home_that_comes_within_the_budget_waits_too(world, telling, shown, claude_is_away):
    world.collect()
    world.sites[0].sell("A1", price=360_000)
    world.collect(after=HOUR)
    world.sites[0].adverts["A1"].states["price"] = 340_000
    world.collect(after=240 * HOUR)
    assert not telling.wanted()
    world.clock.computer_sleeps(HOUR)
    assert tell(telling) == ()
    assert shown == ["1 baisse de prix."]


def test_a_home_is_not_told_before_its_page_is_opened(world, telling, nobody_reads):
    """Another task may judge what the survey has just found: too dear, and the list hides it."""
    asked = []

    def meanwhile(name: str) -> None:
        _judge_batch(world.kit, 0)
        asked.append(telling.wanted())

    world.collect()
    world.sites[0].sell("A1", "A2", "A3", price=900_000)
    world.on_page = meanwhile
    world.collect(after=HOUR)
    assert asked == [False] * 3
    assert not telling.wanted()


def test_a_page_that_is_never_opened_does_not_hide_a_home(world, telling, shown, nobody_reads):
    """So many pages a day, and no more: the home is in the list meanwhile."""
    world.collect()
    world.sites[0].sell("A1")
    world.limit = 0
    world.collect(after=HOUR)
    assert not telling.wanted()
    world.clock.computer_sleeps(HOUR)
    assert tell(telling) == ()
    assert shown == ["1 nouveau bien à trier."]


def test_a_drop_of_a_home_that_a_wider_search_keeps(world, telling, shown, nobody_reads):
    world.sites[0].sell("A1", price=370_000)
    world.collect()
    world.sites[0].adverts["A1"].states["price"] = 360_000
    world.collect(after=192 * HOUR)
    assert not telling.wanted()  # still too dear
    world.search(Criterion("price", Level.REQUIRED, Between(maximum=365_000)), id=1)
    _judge_batch(world.kit, 0)
    assert tell(telling) == ()
    assert shown == ["1 baisse de prix."]


def test_what_the_user_has_just_sent_is_not_told_to_them(world, telling, nobody_reads):
    world.collect()
    world.clock.computer_sleeps(HOUR)
    leave(world)
    asyncio.run(CapturePass(world.kit, Reception(world.kit, world.sites, (Netty(),))).run())
    assert list(world.store.matches.of(1).values())  # it is in the list
    assert not telling.wanted()


def test_a_notice_on_the_screen_was_told_even_if_scout_stops(world, nobody_reads):
    shown, begun, go_on = [], threading.Event(), threading.Event()

    def show(words: str) -> None:
        begun.set()
        go_on.wait(5)
        shown.append(words)

    async def stop() -> None:
        running = asyncio.create_task(TellingPass(world.kit, show, UTC).run())
        await asyncio.to_thread(begun.wait)
        running.cancel()
        go_on.set()
        await asyncio.gather(running, return_exceptions=True)

    world.store.notices.enable(True, START - HOUR)
    arrive(world, "A1")
    asyncio.run(stop())
    assert shown == ["1 nouveau bien à trier."]
    assert world.store.notices.news() == []


def test_a_computer_that_refuses_is_asked_again_later(world, telling, shown, nobody_reads):
    def refuse(words: str) -> None:
        raise NoticeError("Non.")

    arrive(world, "A1")
    assert tell(TellingPass(world.kit, refuse, UTC)) == ("Non.",)
    assert not telling.wanted()  # not every minute
    world.clock.computer_sleeps(30 * MINUTE)
    assert tell(telling) == ()
    assert shown == ["1 nouveau bien à trier."]


def test_turned_off_meanwhile_nothing_shows(world, telling, shown, nobody_reads):
    arrive(world, "A1")
    world.store.notices.enable(False, world.clock.now())
    assert asyncio.run(telling.run()).errors == ()
    assert not shown and not telling.wanted()


@pytest.mark.parametrize(
    ("homes", "drops", "said"),
    [
        (1, 0, "1 nouveau bien à trier."),
        (0, 1, "1 baisse de prix."),
        (12, 3, "12 nouveaux biens à trier, 3 baisses de prix."),
    ],
)
def test_the_words(homes, drops, said):
    news = [News(home, START, home < drops, True) for home in range(homes + drops)]
    assert sentence(news) == said
