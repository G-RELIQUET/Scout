"""The whole module together: the gauge, the guard, the question, the record."""

import asyncio
import logging
from datetime import datetime

import pytest

from scout.brain.calls import Brain
from scout.brain.guard import Guard
from scout.brain.runtime import Claude
from scout.core.errors import (
    BrainError,
    BrainReplyError,
    BudgetReachedError,
    ClaudeSignedOutError,
)
from scout.core.settings import ClaudeSettings
from scout.core.state import BrainCall
from tests.brain.fake_claude import (
    COMMAND,
    COST_TEXT,
    PRIVATE,
    SIGNED_OUT,
    TOKENS,
    FakeClaude,
    result,
    usage_text,
)
from tests.fakes import START, FakeClock

SCHEMA = {"type": "object", "properties": {"garden": {"type": "boolean"}}}


class FakeCalls:
    """Remembers what the store would keep."""

    def __init__(self) -> None:
        self.kept: list[tuple[BrainCall, datetime]] = []

    def record(self, call: BrainCall, now: datetime) -> None:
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
def ask(fake, calls, tmp_path):
    clock = FakeClock()
    claude = Claude(tmp_path / "empty", COMMAND)
    brain = Brain(claude, Guard(claude, ClaudeSettings(), clock), calls, clock)

    def ask(**options):
        question = brain.ask(
            "read", "Maison avec jardin.", system="", schema=SCHEMA, model="haiku", **options
        )
        return asyncio.run(question)

    return ask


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


@pytest.mark.parametrize(
    ("answers", "expected", "message"),
    [
        ({"usage": (result(usage_text(session=80)), 0)}, BudgetReachedError, "remise à zéro"),
        ({"usage": (result(usage_text(week=80)), 0)}, BudgetReachedError, "remise à zéro"),
        ({"usage": (result(usage_text(sonnet=80)), 0)}, BudgetReachedError, "remise à zéro"),
        (SIGNED_OUT, BrainError, "scout login"),
        ({"usage": (result(COST_TEXT), 0)}, BrainError, "mettez Scout à jour"),
        ({"usage": (PRIVATE, 0)}, BrainError, "claude update"),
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
    fake.prints("usage", result(usage_text(session=80)))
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


@pytest.mark.parametrize(
    ("answer", "expected"),
    [(SIGNED_OUT["ask"], ClaudeSignedOutError), (("unknown option", 1), BrainReplyError)],
)
def test_what_never_reached_claude_is_not_recorded(ask, fake, calls, answer, expected):
    fake.prints("ask", *answer)
    with pytest.raises(expected):
        ask()
    assert calls.kept == []
