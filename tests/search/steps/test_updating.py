"""Looking for a newer Scout: once a day, and never in the way."""

import asyncio
import json
from datetime import timedelta

import pytest

from scout.core.errors import PageGoneError, SiteUnreachableError
from scout.search.sources.base import Page
from scout.search.steps.updating import GITHUB, LATEST, UpdatePass

HOUR, DAY = timedelta(hours=1), timedelta(days=1)


class GitHub:
    """The door to it. ``answer``: a text, or an error to raise."""

    def __init__(self) -> None:
        self.answer: str | Exception = json.dumps({"tag_name": "v9.1.0"})
        self.asked: list[str] = []

    def site(self, info) -> "GitHub":
        assert info is GITHUB
        return self

    async def page(self, url: str) -> Page:
        self.asked.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        return Page(url, self.answer)


@pytest.fixture
def github() -> GitHub:
    return GitHub()


@pytest.fixture
def updating(world, github) -> UpdatePass:
    world.store.sources.register((), [GITHUB])
    return UpdatePass(world.kit, github)


def look(updating) -> bool:
    """What the loop does. Whether there was something to do."""
    if not updating.wanted():
        return False
    assert asyncio.run(updating.run()).errors == ()
    return True


def test_a_newer_version_is_known_within_a_day(world, updating, github):
    assert look(updating)
    assert github.asked == [LATEST]
    assert world.store.updates.after("0.1.0") == "9.1.0"
    assert world.store.updates.after("9.1") is None
    world.clock.computer_sleeps(DAY - HOUR)
    assert not look(updating)
    world.clock.computer_sleeps(HOUR)
    github.answer = json.dumps({"tag_name": "9.2"})
    assert look(updating)
    assert world.store.updates.after("0.1.0") == "9.2"


def test_scout_launched_again_does_not_ask_again(world, updating, github):
    look(updating)
    assert not UpdatePass(world.kit, github).wanted()


def test_nothing_was_published_so_far(world, updating, github):
    github.answer = PageGoneError("Cette page n'existe plus.")
    assert look(updating)
    assert world.store.updates.after("0.1.0") is None
    world.clock.computer_sleeps(DAY - HOUR)
    assert not updating.wanted()  # an answer like another: until tomorrow


@pytest.mark.parametrize(
    "answer",
    [
        SiteUnreachableError("Ce site ne répond pas."),
        "<html>",
        "[]",
        "{}",
        '{"tag_name": 3}',
        '{"tag_name": "nightly <script>"}',
        "[" * 200_000,
    ],
    ids=["silent", "page", "list", "empty", "number", "words", "deep"],
)
def test_a_try_that_gives_nothing_is_no_trouble(world, updating, github, answer):
    look(updating)
    world.clock.computer_sleeps(DAY)
    github.answer = answer
    assert look(updating)
    assert world.store.updates.after("0.1.0") == "9.1.0"  # what was known stays
    assert not updating.wanted()
    world.clock.computer_sleeps(HOUR)
    assert updating.wanted()


def test_nobody_is_asked_before_there_is_a_search(world, updating):
    (search,) = world.store.searches.all()
    world.search(id=search.id, active=False)
    assert not updating.wanted()
    world.search(id=search.id)
    assert updating.wanted()


def test_a_clock_set_back_does_not_stop_it(world, updating):
    world.store.updates.keep("9.1.0", world.clock.now() + 300 * DAY)
    assert updating.wanted()


def test_the_user_and_github_may_say_no(world, updating, github):
    world.store.sources.enable(GITHUB.key, enabled=False)
    assert not updating.wanted()
    world.store.sources.enable(GITHUB.key, enabled=True)
    now = world.clock.now()
    world.store.sources.refused(GITHUB.key, now, now + DAY, "Non.")
    assert not updating.wanted()
    world.clock.computer_sleeps(DAY)
    assert look(updating)
    state = world.store.sources.get(GITHUB.key)
    assert (state.refusals, state.problem) == (0, None)  # or each new pause would be longer
