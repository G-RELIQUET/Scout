import pytest

from scout.brain.gauge import parse_usage
from scout.core.errors import GaugeUnreadableError
from scout.core.state import Gauge, Window
from tests.brain.fake_claude import OFFLINE, PRIVATE, SESSION_RESET, WEEK_RESET, usage_report
from tests.fakes import START


def report_with(*rows: object) -> dict:
    return {"rate_limits": {"limits": list(rows)}}


def session_with(**changes: object) -> dict:
    """The usual report, its first row changed."""
    first, *others = usage_report()["rate_limits"]["limits"]
    return report_with({**first, **changes}, *others)


def test_the_report_of_the_command_becomes_figures():
    assert parse_usage(usage_report(session=10, week=6, fable=7), START) == Gauge(
        five_hour=Window(10, SESSION_RESET),
        weekly=Window(6, WEEK_RESET),
        weekly_by_model={"fable": Window(7, WEEK_RESET)},
        read_at=START,
    )


@pytest.mark.parametrize(
    ("percent", "kept"), [(0, 0), (100, 100), (104, 104), (79.0, 79), (79.4, 79), (79.6, 80)]
)
def test_every_percentage_is_kept(percent, kept):
    gauge = parse_usage(usage_report(session=percent, week=percent), START)
    assert (gauge.five_hour.percent, gauge.weekly.percent) == (kept, kept)
    assert type(gauge.five_hour.percent) is int


def test_a_reset_time_of_any_zone_is_the_same_moment():
    gauge = parse_usage(session_with(resets_at="2026-12-23T14:20:00+01:00"), START)
    assert gauge.five_hour.resets_at == SESSION_RESET


@pytest.mark.parametrize(
    "resets_at",
    [None, "", "soon", "2026-12-23T13:20:00", "0001-01-01T00:00:00+02:00", 1798032000],
)
def test_a_doubtful_time_is_no_time(resets_at):
    assert parse_usage(session_with(resets_at=resets_at), START).five_hour == Window(10)


def test_what_scout_does_not_know_changes_nothing():
    rows = usage_report()["rate_limits"]["limits"]
    other_place = {"model": None, "surface": {"display_name": "Ailleurs"}}
    haiku = {"model": {"display_name": "Haiku"}, "surface": None}
    report = report_with(
        *rows,
        {"kind": "monthly", "percent": 99, "resets_at": None, "scope": None},
        {"kind": "monthly_scoped", "percent": 99, "resets_at": None, "scope": haiku},
        {"kind": "weekly_scoped", "percent": 99, "resets_at": None, "scope": other_place},
        {"kind": "weekly_scoped", "percent": 99, "resets_at": None, "scope": None},
    )
    assert parse_usage(report, START) == parse_usage(usage_report(), START)


def test_the_highest_of_two_rows_counts():
    low, high = (usage_report(session=n)["rate_limits"]["limits"] for n in (10, 81))
    for rows in (low + high, high + low):
        assert parse_usage(report_with(*rows), START).five_hour.percent == 81


@pytest.mark.parametrize("report", [OFFLINE, {"rate_limits": None}])
def test_a_server_out_of_reach_is_no_reason_to_update(report):
    with pytest.raises(GaugeUnreadableError, match="connexion Internet"):
        parse_usage(report, START)


SESSION, WEEK = usage_report()["rate_limits"]["limits"]


@pytest.mark.parametrize(
    "report",
    [
        {},
        {PRIVATE: PRIVATE},
        {"rate_limits": PRIVATE},
        {"rate_limits": {}},
        {"rate_limits": {"limits": PRIVATE}},
        report_with(),
        report_with(PRIVATE),
        report_with({PRIVATE: PRIVATE}),
        report_with(SESSION),
        report_with(WEEK),
        session_with(percent=PRIVATE),
        session_with(percent=None),
        session_with(percent="10"),
        session_with(percent=True),
        session_with(percent=float("nan")),
    ],
)
def test_no_figure_is_ever_guessed(report):
    with pytest.raises(GaugeUnreadableError, match="Mettez Scout à jour") as caught:
        parse_usage(report, START)
    assert PRIVATE not in str(caught.value)
    assert caught.value.__suppress_context__  # what surrounds it could quote the report
