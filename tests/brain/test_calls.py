"""The whole module together: the gauge, the guard, the question, the record."""

import asyncio
import logging
from datetime import datetime
from functools import partial

import pytest

from scout.brain.calls import Brain, OnItsOwnLoop
from scout.brain.guard import Guard
from scout.brain.runtime import Claude
from scout.core.errors import (
    BrainReplyError,
    BudgetReachedError,
    ClaudeSignedOutError,
    NotNowError,
    StoreError,
)
from scout.core.settings import ClaudeSettings
from scout.core.state import BrainCall
from tests.brain.fake_claude import (
    COMMAND,
    OFFLINE,
    PRIVATE,
    SIGNED_OUT,
    TOKENS,
    FakeClaude,
    result,
    usage_output,
    usage_report,
)
from tests.fakes import START, FakeClock

SCHEMA = {"type": "object", "properties": {"garden": {"type": "boolean"}}}
QUESTION = partial(
    dict, task="read", prompt="Maison avec jardin.", system="", schema=SCHEMA, model="haiku"
)


class FakeCalls:
    """Remembers what the store would keep."""

    def __init__(self) -> None:
        self.kept: list[tuple[BrainCall, datetime]] = []
        self.error: StoreError | None = None

    def record(self, call: BrainCall, now: datetime) -> None:
        if self.error:
            raise self.error
        self.kept.append((call, now))


@pytest.fixture
def fake(tmp_path, monkeypatch):
    fake = FakeClaude(tmp_path / "fake")
    monkeypatch.setenv("FAKE_CLAUDE", str(fake.folder))
    return fake


@pytest.fixture
def calls():
    return FakeCalls()


@pytest.fixture
def brain(fake, calls, tmp_path):
    clock = FakeClock()
    claude = Claude(tmp_path / "empty", COMMAND)
    return Brain(claude, Guard(claude, ClaudeSettings(), clock), calls, clock)


@pytest.fixture
def question(brain):
    """Asks when it is awaited."""
    return partial(brain.ask, **QUESTION())


@pytest.fixture
def ask(question):
    return lambda **options: asyncio.run(question(**options))


def test_an_answer_is_given_back_and_recorded(ask, fake, calls):
    assert ask() == {"garden": True}
    call = BrainCall(
        task="read",
        model="claude-haiku-5-5",
        input_tokens=1477,
        output_tokens=75,
        duration_ms=1027,
        succeeded=True,
    )
    assert calls.kept == [(call, START)]
    assert len(fake.received("usage")) == len(fake.received("ask")) == 1


def test_a_question_goes_with_its_effort(ask, fake):
    ask(effort="medium")
    options = fake.received("ask")[0]["arguments"]
    assert options[options.index("--effort") + 1] == "medium"


def used(**percents: int) -> dict[str, tuple[str, int]]:
    return {"usage": (usage_output(usage_report(**percents)), 0)}


@pytest.mark.parametrize(
    ("answers", "expected", "message"),
    [
        (used(session=80), BudgetReachedError, "remise à zéro"),
        (used(week=80), BudgetReachedError, "remise à zéro"),
        (used(haiku=80), BudgetReachedError, "remise à zéro"),
        (SIGNED_OUT, NotNowError, "scout login"),
        ({"usage": (usage_output(OFFLINE), 0)}, NotNowError, "connexion Internet"),
        ({"usage": (usage_output(None), 0)}, NotNowError, "claude update"),
        ({"usage": (PRIVATE, 0)}, NotNowError, "claude update"),
    ],
)
def test_nothing_is_sent_when_the_guard_refuses(
    ask, fake, calls, caplog, answers, expected, message
):
    caplog.set_level(logging.DEBUG)
    for request, (output, code) in answers.items():
        fake.prints(request, output, code)
    with pytest.raises(expected, match=message) as caught:
        ask()
    assert isinstance(caught.value, BudgetReachedError) is (expected is BudgetReachedError)
    assert fake.received("ask") == []
    assert calls.kept == []
    assert PRIVATE not in str(caught.value) + caplog.text


def test_the_gauge_is_read_again_before_every_question(ask, fake):
    ask()
    fake.prints("usage", *used(session=80)["usage"])
    with pytest.raises(BudgetReachedError):
        ask()
    assert len(fake.received("ask")) == 1


def test_a_failed_answer_is_recorded_with_its_tokens(ask, fake, calls):
    fake.prints("ask", result("Je ne peux pas.", usage=TOKENS, modelUsage={"claude-haiku-5-5": {}}))
    with pytest.raises(BrainReplyError):
        ask()
    ((call, _),) = calls.kept
    assert (call.model, call.input_tokens, call.output_tokens) == ("claude-haiku-5-5", 1477, 75)
    assert call.succeeded is False


def test_an_answer_that_never_came_is_recorded_too(ask, fake, calls):
    fake.hangs("ask")
    with pytest.raises(BrainReplyError):
        ask(seconds=0.1)
    ((call, _),) = calls.kept
    assert (call.model, call.duration_ms, call.succeeded) == ("haiku", 100, False)
    assert call.input_tokens is call.output_tokens is None  # unknown isn't 0


def test_a_question_cut_short_is_recorded_too(question, fake, calls):
    """A pause does not give back what Claude has already spent."""
    fake.hangs("ask")

    async def scenario() -> None:
        asking = asyncio.create_task(question())
        while not fake.received("ask"):  # noqa: ASYNC110 (another process writes it)
            await asyncio.sleep(0.01)
        asking.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asking

    asyncio.run(asyncio.wait_for(scenario(), 25))
    ((call, _),) = calls.kept
    assert (call.model, call.succeeded) == ("haiku", False)
    assert call.input_tokens is call.output_tokens is None
    assert 0 < call.duration_ms < 60_000


def test_an_answer_already_paid_for_survives_a_failing_store(ask, calls, caplog):
    calls.error = StoreError("Le disque est plein.")
    assert ask() == {"garden": True}
    assert "could not be recorded" in caplog.text


@pytest.mark.parametrize(
    ("answer", "expected"),
    [(SIGNED_OUT["ask"], ClaudeSignedOutError), (("unknown option", 1), BrainReplyError)],
)
def test_what_never_reached_claude_is_not_recorded(ask, fake, calls, answer, expected):
    fake.prints("ask", *answer)
    with pytest.raises(expected):
        ask()
    assert calls.kept == []


# From the dashboard, whose loop can't start a program on Windows


@pytest.fixture
def apart(brain):
    return OnItsOwnLoop(brain)


def from_the_dashboard(scenario):
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(asyncio.wait_for(scenario, 25))


def test_the_dashboard_asks_claude_too(apart, calls):
    assert from_the_dashboard(apart.ask(**QUESTION())) == {"garden": True}
    apart.close()
    assert [call.succeeded for call, _ in calls.kept] == [True]


def test_what_goes_wrong_is_told_to_who_asked(apart, fake, calls):
    fake.prints("usage", *used(session=80)["usage"])
    with pytest.raises(BudgetReachedError, match="remise à zéro"):
        from_the_dashboard(apart.ask(**QUESTION()))
    apart.close()
    assert calls.kept == []


@pytest.mark.parametrize("stops", [False, True])
def test_a_question_given_up_is_stopped(apart, fake, calls, stops):
    """By who asked, or because the dashboard itself stops."""
    fake.hangs("ask")

    async def scenario() -> None:
        asking = asyncio.create_task(apart.ask(**QUESTION()))
        while not fake.received("ask"):  # noqa: ASYNC110 (another process writes it)
            await asyncio.sleep(0.01)
        if stops:
            await asyncio.to_thread(apart.close)
        else:
            asking.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asking

    from_the_dashboard(scenario())
    if not stops:
        apart.close()
    assert [call.succeeded for call, _ in calls.kept] == [False], "its program has ended"
