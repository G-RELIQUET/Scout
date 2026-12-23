from datetime import UTC, datetime, timedelta

import pytest

from scout.brain.gauge import parse_usage
from scout.core.errors import GaugeUnreadableError
from scout.core.state import Gauge, Window
from tests.brain.fake_claude import COST_TEXT, PRIVATE, usage_text
from tests.fakes import START  # 23 December 2026, 9:00 UTC: 10:00 in Paris

WEEK = "Current week (all models): 6% used"


def utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)


def reset(text: str, now: datetime = START) -> datetime | None:
    """The reset time read in ``text``. The percentage must survive in any case."""
    gauge = parse_usage(f"Current session: 10% used · {text}\n{WEEK}", now)
    assert gauge.five_hour.percent == 10
    return gauge.five_hour.resets_at


def test_the_text_of_the_command_becomes_figures():
    assert parse_usage(usage_text(session=10, week=6, fable=7), START) == Gauge(
        five_hour=Window(10, utc(2026, 12, 23, 13, 20)),
        weekly=Window(6, utc(2026, 12, 25, 22)),
        weekly_by_model={"fable": Window(7, utc(2026, 12, 25, 22))},
        read_at=START,
    )


@pytest.mark.parametrize("space", ["\N{NO-BREAK SPACE}", "\N{NARROW NO-BREAK SPACE}", "  "])
def test_any_kind_of_space_will_do(space):
    text = usage_text(sonnet=3).replace(" ", space)
    assert parse_usage(text, START) == parse_usage(usage_text(sonnet=3), START)


@pytest.mark.parametrize("percent", [0, 100, 104])
def test_every_percentage_is_kept(percent):
    gauge = parse_usage(usage_text(session=percent, week=percent), START)
    assert (gauge.five_hour.percent, gauge.weekly.percent) == (percent, percent)


def test_a_window_without_a_reset_time_keeps_its_percentage():
    gauge = parse_usage(f"Current session: 0% used\n{WEEK}", START)
    assert (gauge.five_hour, gauge.weekly) == (Window(0), Window(6))


def test_only_is_not_part_of_the_name_of_a_model():
    gauge = parse_usage(f"{usage_text()}\nCurrent week (Sonnet only): 3% used", START)
    assert gauge.weekly_by_model == {"sonnet": Window(3)}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("resets Dec 24 at 12am (Europe/Paris)", utc(2026, 12, 23, 23)),
        ("resets Dec 24 at 12:30am (Europe/Paris)", utc(2026, 12, 23, 23, 30)),
        ("resets Dec 24 at 12pm (Europe/Paris)", utc(2026, 12, 24, 11)),
        ("resets Dec 24 at 11:05 PM (UTC)", utc(2026, 12, 24, 23, 5)),
        ("resets Dec 24, 3pm (America/New_York)", utc(2026, 12, 24, 20)),
        # Without a date: the next time the clock shows it.
        ("resets 2:20pm (Europe/Paris)", utc(2026, 12, 23, 13, 20)),
        ("resets at 10am (Europe/Paris)", utc(2026, 12, 23, 9)),
        ("resets 9:59am (Europe/Paris)", utc(2026, 12, 24, 8, 59)),
    ],
)
def test_reset_times(text, expected):
    assert reset(text, START + timedelta(seconds=30)) == expected


@pytest.mark.parametrize(
    ("now", "text", "expected"),
    [
        (utc(2026, 12, 31, 12), "Jan 2 at 9am", utc(2027, 1, 2, 9)),
        (utc(2026, 12, 31, 12), "Jan 2, 2027 at 9am", utc(2027, 1, 2, 9)),
        (utc(2027, 1, 1, 0, 5), "Dec 31 at 11:50pm", utc(2026, 12, 31, 23, 50)),  # read late
        (utc(2028, 2, 26, 12), "Feb 29 at 9am", utc(2028, 2, 29, 9)),
    ],
)
def test_the_year_is_the_one_that_makes_sense(now, text, expected):
    assert reset(f"resets {text} (UTC)", now) == expected


@pytest.mark.parametrize(
    "text",
    [
        "resets Dec 23 at 2:20pm (Mars/Olympus)",
        "resets Dec 23 at 2:20pm (Europe)",
        "resets Dec 23 at 2:20pm (../Europe/Paris)",
        "resets Dec 23 at 2:20pm",
        "resets Dec 23 at 14:20 (Europe/Paris)",
        "resets Dec 23 at 13pm (Europe/Paris)",
        "resets Dec 23 at 2:60pm (Europe/Paris)",
        "resets Feb 30 at 2:20pm (Europe/Paris)",
        "resets Jan 1, 0001 at 12am (Europe/Paris)",
        "resets Mon 12:00am (Europe/Paris)",
        "resets in 3 hours",
    ],
)
def test_a_doubtful_time_is_no_time(text):
    assert reset(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "",
        COST_TEXT,
        "Current session: 10% used",
        WEEK,
        f"Current session: 10% left\n{WEEK}",
        f"Current session: 10.5% used\n{WEEK}",
        f"Current session: unknown\n{WEEK}",
        f"Showing last-known usage\n{usage_text()}",
    ],
)
def test_no_figure_is_ever_guessed(text):
    with pytest.raises(GaugeUnreadableError):
        parse_usage(text, START)


def test_the_folders_of_the_user_leave_no_trace():
    assert PRIVATE in usage_text()
    assert PRIVATE not in repr(parse_usage(usage_text(sonnet=3), START))
    with pytest.raises(GaugeUnreadableError) as caught:
        parse_usage(usage_text().replace("session", PRIVATE), START)
    error = caught.value
    assert PRIVATE not in str(error)
    assert (error.__cause__, error.__context__) == (None, None)
