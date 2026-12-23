"""The usage gauge: figures out of the text of ``/usage``."""

import re
from collections.abc import Iterable, Iterator
from contextlib import suppress
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from scout.core.errors import GaugeUnreadableError
from scout.core.state import Gauge, Window

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_DATE = rf"(?P<month>{'|'.join(_MONTHS)})[a-z]* (?P<day>\d{{1,2}})(?:,? (?P<year>20\d{{2}}))?"
_TIME = r"(?P<hour>1[0-2]|0?[1-9])(?::(?P<minute>[0-5]\d))? ?(?P<half>am|pm)"

_WINDOW = re.compile(
    r"Current (?:session|week \((?P<scope>\w[^)]*)\)): (?P<percent>\d+) ?% used(?P<rest>.*)",
    re.IGNORECASE,
)
_RESET = re.compile(
    rf"resets (?:{_DATE}(?:,| at) )?(?:at )?{_TIME} \((?P<zone>[^)]+)\)", re.IGNORECASE
)


def parse_usage(text: str, now: datetime) -> Gauge:
    """Keep the percentages and the reset times, and drop everything else.

    Lines seen on 23 December 2026::

        Current session: 10% used · resets Dec 23 at 2:20pm (Europe/Paris)
        Current week (all models): 6% used · resets Dec 25 at 11pm (Europe/Paris)
        Current week (Fable): 6% used · resets Dec 25 at 11pm (Europe/Paris)

    « Current session » is the 5-hour window. The year is missing: the reset is
    the first such date from ``now`` on, give or take a day, so that 2 January
    read on 31 December is next year. A window without a reset time, or with one
    that can't be read, keeps its percentage.

    ``GaugeUnreadableError`` when the session or the week of all models has no
    percentage, or when the text says « last-known usage »: the server could not be
    asked, and the figures may be an hour old. Never guess: a wrong gauge would eat
    the user's own usage.
    """
    windows: dict[str, Window] = {}
    for line in text.splitlines():
        found = _WINDOW.match(" ".join(line.split()))  # no-break spaces become plain ones
        if found:
            name = (found["scope"] or "session").lower().removesuffix(" only")
            window = Window(int(found["percent"]), _reset_time(found["rest"], now))
            windows.setdefault(name, window)  # lines further down hold the user's own words
    five_hour = windows.pop("session", None)
    weekly = windows.pop("all models", None)
    stale = "last-known usage" in text.lower()
    if five_hour is None or weekly is None or stale:
        raise GaugeUnreadableError(
            "Scout n'arrive pas à lire votre consommation Claude, et n'appelle pas Claude"
            " sans la connaître. Si ce message reste, mettez Scout à jour."
        )
    return Gauge(five_hour=five_hour, weekly=weekly, read_at=now, weekly_by_model=windows)


def _reset_time(text: str, now: datetime) -> datetime | None:
    """« resets Dec 23 at 2:20pm (Europe/Paris) », in UTC. None when in doubt."""
    found = _RESET.search(text)
    if found is None:
        return None
    try:
        zone = ZoneInfo(found["zone"])
    except (KeyError, ValueError, OSError):  # unknown, malformed, or the name of a folder
        return None
    today = now.astimezone(zone).date()
    if found["month"]:
        month = _MONTHS.index(found["month"].lower()) + 1
        years = [int(found["year"])] if found["year"] else range(today.year - 1, today.year + 2)
        days = _same_day(month, int(found["day"]), years)
        earliest = now - timedelta(days=1)
    else:
        days = (today, today + timedelta(days=1))
        earliest = now.replace(second=0, microsecond=0)  # 2:20pm is still now at 2:20:30
    hour = int(found["hour"]) % 12 + (12 if found["half"].lower() == "pm" else 0)
    at = time(hour, int(found["minute"] or 0))
    moments = (datetime.combine(day, at, zone).astimezone(UTC) for day in days)
    return next((moment for moment in moments if moment >= earliest), None)


def _same_day(month: int, day: int, years: Iterable[int]) -> Iterator[date]:
    """Years without that day are skipped: 29 February."""
    for year in years:
        with suppress(ValueError):
            yield date(year, month, day)
