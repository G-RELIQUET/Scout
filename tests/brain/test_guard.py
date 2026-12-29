import asyncio
from dataclasses import replace

import pytest

from scout.brain.guard import Guard, Permission, Ruling
from scout.brain.runtime import Account
from scout.core.errors import BrainReplyError, ClaudeMissingError, GaugeUnreadableError
from scout.core.settings import ClaudeSettings
from scout.core.state import PauseReason
from tests.brain.fake_claude import OFFLINE, PRIVATE, SESSION_RESET, WEEK_RESET, usage_report
from tests.fakes import START, FakeClock

GO, NO_CLAUDE, STOP = Permission.GO, Permission.NO_CLAUDE, Permission.STOP
FIVE_HOUR, WEEKLY = PauseReason.FIVE_HOUR_LIMIT, PauseReason.WEEKLY_LIMIT
SUBSCRIBER = Account(signed_in=True, plan="max")


class StubClaude:
    """Says what it is told to say, without any process."""

    def __init__(self, usage: dict | Exception, account: Account | Exception = SUBSCRIBER) -> None:
        self._usage = usage
        self._account = account

    async def usage(self) -> dict:
        return self._say(self._usage)

    async def account(self) -> Account:
        return self._say(self._account)

    @staticmethod
    def _say(answer):
        if isinstance(answer, Exception):
            raise answer
        return answer


def check(usage: dict | Exception, account: Account | Exception = SUBSCRIBER, **settings) -> Ruling:
    guard = Guard(StubClaude(usage, account), ClaudeSettings(**settings), FakeClock())
    return asyncio.run(guard.check())


@pytest.mark.parametrize(
    "window", ["session", "week", "sonnet", "haiku", "sonnet 5.6", "claude sonnet 5.6"]
)
def test_scout_stops_at_80_percent_of_any_limit_it_uses(window):
    below, reached = (
        check(usage_report(**{window: percent}), scoring_model="sonnet") for percent in (79, 80)
    )
    assert (below.permission, below.pause_reason, below.resume_at) == (GO, None, None)
    assert reached.permission is STOP
    assert reached.pause_reason is (FIVE_HOUR if window == "session" else WEEKLY)
    assert reached.resume_at == (SESSION_RESET if window == "session" else WEEK_RESET)
    assert below.gauge and reached.gauge
    assert below.problem is reached.problem is None


def test_it_says_at_how_many_percent_it_stops():
    """The one of the window that Scout waits for."""
    limits = {"five_hour_max_percent": 40, "weekly_max_percent": 60}
    assert check(usage_report(session=39, week=59), **limits).stops_at is None
    assert check(usage_report(session=45, week=10), **limits).stops_at == 40
    assert check(usage_report(session=45, week=70), **limits).stops_at == 60


def test_what_the_user_chooses_meanwhile_counts_at_the_next_reading():
    chosen = {}
    guard = Guard(
        StubClaude(usage_report(session=70, week=10)),
        ClaudeSettings(),
        FakeClock(),
        limits=lambda settings: replace(settings, **chosen),
    )
    assert asyncio.run(guard.check()).permission is GO
    chosen["five_hour_max_percent"] = 65
    stopped = asyncio.run(guard.check())
    assert (stopped.permission, stopped.stops_at) == (STOP, 65)
    chosen["five_hour_max_percent"] = 75
    assert asyncio.run(guard.check()).permission is GO


def test_the_thresholds_are_the_ones_of_the_settings():
    report = usage_report(session=50, week=60)
    assert check(report, five_hour_max_percent=51, weekly_max_percent=61).permission is GO
    assert check(report, five_hour_max_percent=50).pause_reason is FIVE_HOUR
    assert check(report, weekly_max_percent=60).pause_reason is WEEKLY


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
    assert check(usage_report(sonnet=100), scoring_model=model).permission is permission
    assert (
        check(usage_report(sonnet=100), reading_model=model, scoring_model="haiku").permission
        is permission
    )


def test_a_guard_looks_at_the_models_it_was_given():
    """The dashboard asks another one than the loop: neither stops the other."""
    settings = ClaudeSettings(reading_model="haiku", scoring_model="haiku", sentence_model="sonnet")
    claude, clock = StubClaude(usage_report(sonnet=100), SUBSCRIBER), FakeClock()
    assert asyncio.run(Guard(claude, settings, clock).check()).permission is GO
    ruling = asyncio.run(Guard(claude, settings, clock, [settings.sentence_model]).check())
    assert (ruling.permission, ruling.pause_reason) == (STOP, WEEKLY)


def test_scout_resumes_after_the_last_reset_of_the_limits_reached():
    both = check(usage_report(session=100, week=80))
    assert (both.pause_reason, both.resume_at) == (WEEKLY, WEEK_RESET)
    week_first = check(usage_report(session=100, week=80, week_reset=START))
    assert (week_first.pause_reason, week_first.resume_at) == (FIVE_HOUR, SESSION_RESET)


def test_no_time_is_given_when_one_of_the_resets_is_unknown():
    unknown = check(usage_report(session=80, week=80, session_reset=None))
    assert (unknown.permission, unknown.resume_at) == (STOP, None)
    untouched = check(usage_report(session=80, week_reset=None))
    assert untouched.resume_at == SESSION_RESET


UNREADABLE = GaugeUnreadableError("La jauge est illisible.")


@pytest.mark.parametrize(
    ("usage", "account", "advice"),
    [
        (ClaudeMissingError("Installez Claude Code."), SUBSCRIBER, "Installez Claude Code."),
        (UNREADABLE, Account(signed_in=False), "« scout login »"),
        (OFFLINE, Account(signed_in=False), "« scout login »"),
        (UNREADABLE, Account(signed_in=True), "abonnement"),
        (UNREADABLE, SUBSCRIBER, "La jauge est illisible."),
        (OFFLINE, SUBSCRIBER, "connexion Internet"),
        ({PRIVATE: PRIVATE}, SUBSCRIBER, "Mettez Scout à jour"),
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
        (UNREADABLE, Account(signed_in=False)),
        (UNREADABLE, Account(signed_in=True)),
        (UNREADABLE, SUBSCRIBER),
        (OFFLINE, SUBSCRIBER),
        ({}, SUBSCRIBER),
    ]
    assert len({check(*cause).problem for cause in causes}) == len(causes)
