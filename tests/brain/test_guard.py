import asyncio
from datetime import UTC, datetime

import pytest

from scout.brain.guard import Guard, Permission, Ruling
from scout.brain.runtime import Account
from scout.core.errors import BrainReplyError, ClaudeMissingError, GaugeUnreadableError
from scout.core.settings import ClaudeSettings
from scout.core.state import PauseReason
from tests.brain.fake_claude import COST_TEXT, PRIVATE, usage_text
from tests.fakes import FakeClock

GO, NO_CLAUDE, STOP = Permission.GO, Permission.NO_CLAUDE, Permission.STOP
FIVE_HOUR, WEEKLY = PauseReason.FIVE_HOUR_LIMIT, PauseReason.WEEKLY_LIMIT
SESSION_RESET = datetime(2026, 12, 23, 13, 20, tzinfo=UTC)
WEEK_RESET = datetime(2026, 12, 25, 22, 0, tzinfo=UTC)
SUBSCRIBER = Account(signed_in=True, plan="max")


class StubClaude:
    """Says what it is told to say, without any process."""

    def __init__(self, usage: str | Exception, account: Account | Exception = SUBSCRIBER) -> None:
        self._usage = usage
        self._account = account

    async def usage(self) -> str:
        return self._say(self._usage)

    async def account(self) -> Account:
        return self._say(self._account)

    @staticmethod
    def _say(answer):
        if isinstance(answer, Exception):
            raise answer
        return answer


def check(usage: str | Exception, account: Account | Exception = SUBSCRIBER, **settings) -> Ruling:
    guard = Guard(StubClaude(usage, account), ClaudeSettings(**settings), FakeClock())
    return asyncio.run(guard.check())


@pytest.mark.parametrize("window", ["session", "week", "sonnet", "haiku"])
def test_scout_stops_at_80_percent_of_any_limit_it_uses(window):
    below, reached = check(usage_text(**{window: 79})), check(usage_text(**{window: 80}))
    assert (below.permission, below.pause_reason, below.resume_at) == (GO, None, None)
    assert reached.permission is STOP
    assert reached.pause_reason is (FIVE_HOUR if window == "session" else WEEKLY)
    assert reached.resume_at == (SESSION_RESET if window == "session" else WEEK_RESET)
    assert below.gauge and reached.gauge
    assert below.problem is reached.problem is None


def test_the_thresholds_are_the_ones_of_the_settings():
    text = usage_text(session=50, week=60)
    assert check(text, five_hour_max_percent=51, weekly_max_percent=61).permission is GO
    assert check(text, five_hour_max_percent=50).pause_reason is FIVE_HOUR
    assert check(text, weekly_max_percent=60).pause_reason is WEEKLY


@pytest.mark.parametrize(
    ("model", "permission"),
    [
        ("sonnet", STOP),
        ("claude-sonnet-5-6", STOP),
        ("Claude-Sonnet-5-6", STOP),
        ("opus", GO),
        ("claude-opus-5-6", GO),
    ],
)
def test_the_week_of_a_model_counts_only_when_scout_uses_it(model, permission):
    assert check(usage_text(sonnet=100), scoring_model=model).permission is permission
    assert (
        check(usage_text(sonnet=100), reading_model=model, scoring_model="haiku").permission
        is permission
    )


def test_scout_resumes_after_the_last_reset_of_the_limits_reached():
    both = check(usage_text(session=100, week=80))
    assert (both.pause_reason, both.resume_at) == (WEEKLY, WEEK_RESET)
    week_first = usage_text(session=100, week=80).replace("Dec 25 at 11pm", "Dec 23 at 1pm")
    assert (check(week_first).pause_reason, check(week_first).resume_at) == (
        FIVE_HOUR,
        SESSION_RESET,
    )


def test_no_time_is_given_when_one_of_the_resets_is_unknown():
    text = usage_text(session=80, week=80)
    unknown = check(text.replace("resets Dec 23 at 2:20pm", "resets soon"))
    assert (unknown.permission, unknown.resume_at) == (STOP, None)
    untouched = check(usage_text(session=80).replace("resets Dec 25 at 11pm", "resets soon"))
    assert untouched.resume_at == SESSION_RESET


UNREADABLE = GaugeUnreadableError("La jauge est illisible.")


@pytest.mark.parametrize(
    ("usage", "account", "advice"),
    [
        (ClaudeMissingError("Installez Claude Code."), SUBSCRIBER, "Installez Claude Code."),
        (COST_TEXT, Account(signed_in=False), "« scout login »"),
        (UNREADABLE, Account(signed_in=False), "« scout login »"),
        (COST_TEXT, Account(signed_in=True), "abonnement"),
        (COST_TEXT, SUBSCRIBER, "mettez Scout à jour"),
        (UNREADABLE, SUBSCRIBER, "La jauge est illisible."),
        (f"{PRIVATE}: 10%", SUBSCRIBER, "mettez Scout à jour"),
        (UNREADABLE, BrainReplyError("Mettez Claude Code à jour."), "Mettez Claude Code à jour."),
        (UNREADABLE, ClaudeMissingError("Installez Claude Code."), "Installez Claude Code."),
    ],
)
def test_without_a_gauge_claude_is_not_used_and_the_user_knows_why(usage, account, advice):
    ruling = check(usage, account)
    assert ruling == Ruling(permission=NO_CLAUDE, problem=ruling.problem)
    assert advice in ruling.problem
    assert PRIVATE not in ruling.problem


def test_each_cause_has_its_own_problem():
    causes = [
        (ClaudeMissingError("Installez Claude Code."), SUBSCRIBER),
        (COST_TEXT, Account(signed_in=False)),
        (COST_TEXT, Account(signed_in=True)),
        (COST_TEXT, SUBSCRIBER),
        ("", SUBSCRIBER),
    ]
    assert len({check(*cause).problem for cause in causes}) == len(causes)
