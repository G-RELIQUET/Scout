import time
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from scout.core.errors import TRIES_AGAIN
from scout.core.french import (
    about,
    clock_time,
    day_of,
    duration,
    euros,
    in_short,
    limit_reached,
    measure,
    month_of,
    number,
    percent,
    when,
    without_promise,
)
from scout.search.mail import imap

PARIS = ZoneInfo("Europe/Paris")


def paris(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=PARIS)


NOW = paris(2026, 12, 23, 9, 0)


def unbroken(text: str) -> str:
    """« _ » stands for the space at which a line never ends."""
    return text.replace("_", "\u00a0")


@pytest.mark.parametrize(
    ("hour", "minute", "text"),
    [(14, 20, "14_h_20"), (9, 5, "9_h_05"), (0, 0, "0_h_00"), (23, 59, "23_h_59")],
)
def test_the_time_of_day(hour, minute, text):
    assert clock_time(NOW.replace(hour=hour, minute=minute), PARIS) == unbroken(text)


@pytest.mark.parametrize(
    ("moment", "text"),
    [
        (paris(2026, 12, 23, 14, 20), "aujourd'hui à 14_h_20"),
        (paris(2026, 12, 23, 0, 0), "aujourd'hui à 0_h_00"),
        (paris(2026, 12, 24, 0, 0), "demain à 0_h_00"),
        (paris(2026, 12, 22, 23, 0), "hier à 23_h_00"),
        (paris(2026, 12, 25, 23, 0), "vendredi 25 décembre à 23_h_00"),
        (paris(2026, 12, 1, 8, 0), "mardi 1er décembre à 8_h_00"),
        (paris(2027, 1, 1, 8, 0), "vendredi 1er janvier 2027 à 8_h_00"),
        (paris(2025, 8, 11, 8, 0), "lundi 11 août 2025 à 8_h_00"),
    ],
)
def test_the_day_is_as_short_as_clarity_allows(moment, text):
    assert when(moment, NOW, PARIS) == unbroken(text)


def test_new_year_is_tomorrow_before_it_is_another_year():
    eve = paris(2026, 12, 31, 22, 0)
    assert when(paris(2027, 1, 1, 8, 0), eve, PARIS) == unbroken("demain à 8_h_00")


def test_days_are_those_of_the_zone_and_not_of_utc():
    late = datetime(2026, 12, 23, 23, 30, tzinfo=UTC)
    assert when(late, NOW, PARIS) == unbroken("demain à 0_h_30")
    assert when(late, NOW, UTC) == unbroken("aujourd'hui à 23_h_30")
    assert when(paris(2026, 12, 24, 8, 0), late, PARIS) == unbroken("aujourd'hui à 8_h_00")


def test_a_day_when_the_clocks_change_is_still_one_day():
    # 25 hours apart, then 23 hours apart.
    for end, begin, text in [
        (paris(2026, 10, 25, 23, 30), paris(2026, 10, 24, 23, 30), "demain à 23_h_30"),
        (paris(2027, 3, 29, 0, 0), paris(2027, 3, 28, 0, 0), "demain à 0_h_00"),
    ]:
        assert when(end, begin, PARIS) == unbroken(text)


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
    assert [clock_time(winter), clock_time(summer)] == [unbroken("13_h_00"), unbroken("14_h_00")]
    # Seen from winter, a summer time keeps the clock of summer.
    assert when(summer, winter) == unbroken("mercredi 15 juillet à 14_h_00")


@pytest.mark.parametrize(
    ("length", "text"),
    [
        (timedelta(seconds=-5), "moins d'une minute"),
        (timedelta(seconds=59), "moins d'une minute"),
        (timedelta(minutes=1), "1_minute"),
        (timedelta(minutes=5, seconds=50), "5_minutes"),
        (timedelta(hours=1), "1_heure"),
        (timedelta(hours=2, minutes=5), "2_h_05"),
        (timedelta(hours=5), "5_heures"),
        (timedelta(hours=23, minutes=59), "23_h_59"),
        (timedelta(days=1), "1_jour"),
        (timedelta(days=3, hours=2), "3_jours"),
    ],
)
def test_durations(length, text):
    assert duration(length) == unbroken(text)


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
    assert percent(2.5) == "2,5\u202f%"
    assert measure(92.0, "m²") == "92\u202fm²"
    assert euros(350_000) == "350\u202f000\u202f€"
    assert euros(1250.5) == "1\u202f250,50\u202f€"


@pytest.mark.parametrize(
    ("sentence", "text"),
    [
        ("Ce site ne répond pas.", "Safti : ce site ne répond pas."),
        ("À relire.", "Safti : à relire."),
        ("Scout ne le lit plus.", "Safti : Scout ne le lit plus."),
        ("", "Safti : "),
    ],
)
def test_what_a_site_says_follows_its_name(sentence, text):
    assert about("Safti", sentence) == text


@pytest.mark.parametrize("problem", imap._WRONG_AT.values(), ids=imap._WRONG_AT)
def test_a_mail_provider_keeps_the_capital_of_its_name(problem):
    assert about("Boîte aux alertes", problem) == f"Boîte aux alertes : {problem}"


@pytest.mark.parametrize(
    ("problem", "text"),
    [
        (f"Ce site ne répond pas. {TRIES_AGAIN}", "Ce site ne répond pas."),
        (f"Une panne. {TRIES_AGAIN} Si elle dure, écrivez.", "Une panne. Si elle dure, écrivez."),
        ("Ce site a changé.", "Ce site a changé."),
    ],
)
def test_nobody_promises_what_a_stopped_scout_will_not_do(problem, text):
    assert without_promise(problem) == text


@pytest.mark.parametrize(
    ("day", "text", "month"),
    [
        (date(2027, 1, 5), "5 janvier 2027", "janvier 2027"),
        (date(2027, 5, 1), "1er mai 2027", "mai 2027"),
        (date(2026, 8, 31), "31 août 2026", "août 2026"),
    ],
)
def test_a_day_in_full(day, text, month):
    assert (day_of(day), month_of(day)) == (text, month)


@pytest.mark.parametrize(
    ("minutes", "text"),
    [(5, "5 min"), (55, "55 min"), (60, "1 h"), (75, "1 h 15"), (125, "2 h 05"), (180, "3 h")],
)
def test_a_trip_in_short(minutes, text):
    assert in_short(minutes).replace("\u00a0", " ") == text


def test_why_scout_waits_names_the_limit_and_never_invents_a_percentage():
    rest = ", et Scout vous laisse le reste"
    said = "Votre abonnement Claude a atteint 65 % de sa limite de 5 heures"
    assert limit_reached(False, 65).replace("\u202f", " ") == said + rest
    unknown = limit_reached(True, None)  # told by an older loop
    assert unknown == "Votre abonnement Claude a presque atteint sa limite de la semaine" + rest
