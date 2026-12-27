"""A pass stopped anywhere, then a whole one: the same as a single pass that nothing stopped."""

import asyncio
import logging
import shutil
import sqlite3
from collections.abc import Callable, Coroutine, Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from itertools import count
from pathlib import Path
from typing import Any

import pytest

from scout.core.errors import PageGoneError, SiteChangedError, SiteUnreachableError
from scout.search.steps import collect, discover
from scout.store import Store
from scout.store.database import Database
from tests.search.steps.world import DAY, HOUR, NANTES_AND_REZE, Site, World


@pytest.fixture(autouse=True)
def one_thing_at_a_time(monkeypatch, caplog):
    """No thread: each run waits at the same places. And small batches: they are cut too."""

    async def at_once(work, *arguments, **options):
        return work(*arguments, **options)

    monkeypatch.setattr(asyncio, "to_thread", at_once)
    monkeypatch.setattr(discover, "_BATCH", 2)
    caplog.set_level(logging.CRITICAL)  # the same failures, a hundred times


@pytest.fixture
def first_pass(tmp_path) -> World:
    """Two sites that Scout never saw. One of them doesn't answer."""
    site, silent = Site("un"), Site("deux")
    site.sell("A1", "A2", "A3")
    silent.failure = SiteUnreachableError("Ce site ne répond pas.")
    return World.open(tmp_path / "ready.db", site, silent)


@pytest.fixture
def later_pass(tmp_path) -> World:
    """The next day, when everything that may happen does."""
    first, second = Site("un"), Site("deux")
    world = World.open(tmp_path / "ready.db", first, second)
    first.sell("late", "kept", "sold", "gone")
    second.sell("odd")
    world.limit = 3  # « late » has to wait
    world.collect()
    assert world.listing("late", "un").opened_at is None
    del first.adverts["sold"]
    world.limit = 0
    world.collect(after=HOUR)  # missing once already
    world.limit = 300
    world.clock.computer_sleeps(DAY + HOUR)
    world.search(NANTES_AND_REZE, id=1)
    first.sell("kept", kind="house-4", price=280_000)  # another address, another price
    first.adverts["gone"].at_the_door = PageGoneError("Cette page n'existe plus.")
    first.sell("fresh")
    first.sell("around", place="reze-44400")
    second.adverts["odd"].in_the_page = SiteChangedError("Cette page est illisible.")
    return world


def cancel(world: World, at: int) -> bool:
    """A pass cancelled the ``at``-th time that it waits. False when it never waits so often."""
    waits, asked_until_then = count(1), []

    def about_to_wait() -> None:
        if next(waits) == at:
            work.cancel()
            asked_until_then.append(list(world.asked))

    def watch(loop: asyncio.AbstractEventLoop, coroutine: Coroutine, **options: Any) -> Any:
        return asyncio.Task(Watched(coroutine, about_to_wait), loop=loop, **options)

    async def main() -> None:
        nonlocal work
        asyncio.get_running_loop().set_task_factory(watch)
        work = asyncio.create_task(collect(world.kit, world.sites, world))
        await asyncio.wait({work})

    work = None
    asyncio.run(main())
    if not asked_until_then:
        return False
    assert work.cancelled(), f"cancelled at {at}: the pass hid it"
    assert [world.asked] == asked_until_then, f"cancelled at {at}: the pass went on"
    return True


class Watched(Coroutine):
    """Does this work, and says so each time that it is about to wait."""

    def __init__(self, work: Coroutine, about_to_wait: Callable[[], None]) -> None:
        self._work = work
        self._about_to_wait = about_to_wait

    def send(self, value: Any) -> Any:
        awaited = self._work.send(value)
        self._about_to_wait()
        return awaited

    def throw(self, *error: Any) -> Any:
        awaited = self._work.throw(*error)
        self._about_to_wait()
        return awaited

    def close(self) -> None:
        self._work.close()

    def __await__(self) -> Iterator[Any]:
        return self._work.__await__()


def kill(world: World, at: int) -> bool:
    """A pass that writes nothing from the ``at``-th time on. False when it never does so often."""
    write, writes = Database.write, count(1)

    def write_or_die(database: Database) -> Any:
        if next(writes) >= at:
            raise PowerCut
        return write(database)

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(Database, "write", write_or_die)
        try:
            world.collect()
        except PowerCut:
            return True
    return False


class PowerCut(BaseException):
    """Nothing can hide it, as when the computer dies."""


@contextmanager
def copy_of(world: World, path: Path) -> Iterator[World]:
    """The same sites at the same moment, with a data folder of its own."""
    shutil.copy(world.path, path)
    with closing(sqlite3.connect(path)) as held:  # SQLite then tidies the file once, at the end
        held.execute("SELECT 1 FROM sqlite_schema").fetchone()
        yield replace(world, path=path, store=Store.open(path), asked=[], sent=[])


def left_in(world: World) -> tuple[Any, ...]:
    """All that the passes saved, except the numbers given in the order of arrival."""
    store, listings = world.store, {}
    for site in world.sites:
        for name, known in store.listings.known(site.info.key).items():
            listing = store.listings.get(known.id)
            verdicts = store.matches.of(listing.property_id)
            listings[site.info.key, name] = replace(listing, id=0, property_id=0), verdicts
    # A page counted as unreadable just before a power cut counts once more after it.
    states = [replace(one, unreadable=0) for one in store.sources.all()]
    return listings, [(one, store.sources.coverage(one.info.key)) for one in states]


def assert_nothing_is_false(stopped: Any, before: Any, after: Any) -> None:
    """A site is in trouble, or a listing withdrawn, only if it was or if it is in the end."""
    (listings, states), (_, former), (expected, latter) = stopped, before, after
    for (one, _), (then, _), (at_last, _) in zip(states, former, latter, strict=True):
        assert (one.status, one.problem) in {(s.status, s.problem) for s in (then, at_last)}
    for name, (one, _) in listings.items():
        assert one.withdrawn_at is None or expected[name][0].withdrawn_at is not None


@pytest.mark.parametrize(
    ("stop", "a_pass"), [(cancel, "first_pass"), (cancel, "later_pass"), (kill, "later_pass")]
)
def test_a_pass_stopped_at_any_moment_loses_nothing(stop, a_pass, tmp_path, request):
    ready = request.getfixturevalue(a_pass)
    with copy_of(ready, tmp_path / "whole.db") as whole:
        before = left_in(whole)
        whole.collect()
        after = left_in(whole)
    for at in count(1):
        with copy_of(ready, tmp_path / "stopped.db") as world:
            if not stop(world, at):
                break
            assert_nothing_is_false(left_in(world), before, after)
            world.collect()
            assert left_in(world) == after, f"stopped at {at}"
            came_twice = len(world.sent) - len(whole.sent)
            # A page that came is always saved, unless the computer died in between.
            assert came_twice <= (len(world.sites) if stop is kill else 0), f"stopped at {at}"
    assert at > 20
