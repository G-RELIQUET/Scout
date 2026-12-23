import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from scout.core.french import clock_time, duration, euros, number, percent, when

PARIS = ZoneInfo("Europe/Paris")


def paris(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=PARIS)


NOW = paris(2026, 12, 23, 9, 0)


@pytest.mark.parametrize(
    ("hour", "minute", "text"),
    [(14, 20, "14 h 20"), (9, 5, "9 h 05"), (0, 0, "0 h 00"), (23, 59, "23 h 59")],
)
def test_the_time_of_day(hour, minute, text):
    assert clock_time(NOW.replace(hour=hour, minute=minute), PARIS) == text


@pytest.mark.parametrize(
    ("moment", "text"),
    [
        (paris(2026, 12, 23, 14, 20), "aujourd'hui à 14 h 20"),
        (paris(2026, 12, 23, 0, 0), "aujourd'hui à 0 h 00"),
        (paris(2026, 12, 24, 0, 0), "demain à 0 h 00"),
        (paris(2026, 12, 22, 23, 0), "hier à 23 h 00"),
        (paris(2026, 12, 25, 23, 0), "vendredi 25 décembre à 23 h 00"),
        (paris(2026, 12, 1, 8, 0), "mardi 1er décembre à 8 h 00"),
        (paris(2027, 1, 1, 8, 0), "vendredi 1er janvier 2027 à 8 h 00"),
        (paris(2025, 8, 11, 8, 0), "lundi 11 août 2025 à 8 h 00"),
    ],
)
def test_the_day_is_as_short_as_clarity_allows(moment, text):
    assert when(moment, NOW, PARIS) == text


def test_new_year_is_tomorrow_before_it_is_another_year():
    assert when(paris(2027, 1, 1, 8, 0), paris(2026, 12, 31, 22, 0), PARIS) == "demain à 8 h 00"


def test_days_are_those_of_the_zone_and_not_of_utc():
    late = datetime(2026, 12, 23, 23, 30, tzinfo=UTC)
    assert when(late, NOW, PARIS) == "demain à 0 h 30"
    assert when(late, NOW, UTC) == "aujourd'hui à 23 h 30"
    assert when(paris(2026, 12, 24, 8, 0), late, PARIS) == "aujourd'hui à 8 h 00"


def test_a_day_when_the_clocks_change_is_still_one_day():
    # 25 hours apart, then 23 hours apart.
    assert when(paris(2026, 10, 25, 23, 30), paris(2026, 10, 24, 23, 30), PARIS) == (
        "demain à 23 h 30"
    )
    assert when(paris(2027, 3, 29, 0, 0), paris(2027, 3, 28, 0, 0), PARIS) == "demain à 0 h 00"


@pytest.fixture
def computer_in_paris(monkeypatch):
    if not hasattr(time, "tzset"):
        pytest.skip("on Windows, one program can't change its own zone")
    with monkeypatch.context() as patch:
        patch.setenv("TZ", "CET-1CEST,M3.5.0,M10.5.0/3")
        time.tzset()
        yield
    time.tzset()


def test_the_zone_is_the_one_of_the_computer(computer_in_paris):
    winter, summer = (datetime(2026, month, 15, 12, 0, tzinfo=UTC) for month in (1, 7))
    assert (clock_time(winter), clock_time(summer)) == ("13 h 00", "14 h 00")
    # Seen from winter, a summer time keeps the clock of summer.
    assert when(summer, winter) == "mercredi 15 juillet à 14 h 00"


@pytest.mark.parametrize(
    ("length", "text"),
    [
        (timedelta(seconds=-5), "moins d'une minute"),
        (timedelta(seconds=59), "moins d'une minute"),
        (timedelta(minutes=1), "1 minute"),
        (timedelta(minutes=5, seconds=50), "5 minutes"),
        (timedelta(hours=1), "1 heure"),
        (timedelta(hours=2, minutes=5), "2 h 05"),
        (timedelta(hours=5), "5 heures"),
        (timedelta(hours=23, minutes=59), "23 h 59"),
        (timedelta(days=1), "1 jour"),
        (timedelta(days=3, hours=2), "3 jours"),
    ],
)
def test_durations(length, text):
    assert duration(length) == text


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0, "0"),
        (-0.001, "0"),
        (10, "10"),
        (999, "999"),
        (350_000, "350\u202f000"),
        (1_250_000.0, "1\u202f250\u202f000"),
        (92.5, "92,5"),
        (92.25, "92,25"),
        (0.1 + 0.2, "0,3"),
        (1234.567, "1\u202f234,57"),
        (-15_000, "-15\u202f000"),
    ],
)
def test_numbers(value, text):
    assert number(value) == text


def test_units():
    assert percent(80) == "80\u202f%"
    assert euros(350_000) == "350\u202f000\u202f€"
    assert euros(1250.5) == "1\u202f250,50\u202f€"
