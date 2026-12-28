"""The usage gauge: figures out of the report of ``/usage``."""

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from scout.core.codec import from_plain
from scout.core.errors import TRIES_AGAIN, GaugeUnreadableError
from scout.core.state import Gauge, Window


def parse_usage(report: Mapping[str, Any], now: datetime) -> Gauge:
    """Keep the percentages and the reset times, and drop everything else.

    One row per limit, in ``rate_limits.limits``. Seen on 23 December 2026::

        {"kind": "session", "percent": 10, "resets_at": "2026-12-23T13:20:00+00:00"}
        {"kind": "weekly_all", "percent": 6, "resets_at": "2026-12-25T22:00:00+00:00"}
        {"kind": "weekly_scoped", …, "scope": {"model": {"display_name": "Fable"}}}

    « session » is the 5-hour window. The server decides which rows there are:
    those Scout doesn't know, or that are not about a model, are ignored. A limit
    without a reset time, or with one that can't be read, keeps its percentage.
    Of two rows for the same limit, the highest counts.

    ``GaugeUnreadableError`` when there are no rows, because the server could not
    be asked, and when the session or the week of all models has no percentage.
    Never guess: a wrong gauge would eat the user's own usage.
    """
    try:
        rows = report["rate_limits"] and report["rate_limits"]["limits"]
        if rows is not None:
            windows = _windows(rows)
            return Gauge(
                five_hour=windows.pop("session"),
                weekly=windows.pop("weekly_all"),
                read_at=now,
                weekly_by_model=windows,
            )
    except (AttributeError, KeyError, TypeError, ValueError):  # another shape, one day
        raise GaugeUnreadableError(
            "Scout ne comprend plus la consommation que donne Claude Code, et n'appelle pas Claude"
            " sans la connaître. Mettez Scout à jour."
        ) from None
    raise GaugeUnreadableError(
        "Claude Code n'arrive pas à lire votre consommation, et Scout n'appelle pas Claude sans la"
        f" connaître. {TRIES_AGAIN} Vérifiez votre connexion Internet. Si ce message reste, lancez"
        " la commande « scout login »."
    )


def _windows(rows: Iterable[Mapping[str, Any]]) -> dict[str, Window]:
    windows: dict[str, Window] = {}
    for row in rows:
        if name := _name(row):
            percent = round(from_plain(float, row["percent"]))
            if name not in windows or percent > windows[name].percent:
                windows[name] = Window(percent, _reset_time(row.get("resets_at")))
    return windows


def _name(row: Mapping[str, Any]) -> str | None:
    """What it limits: its kind, or a model. None for the rows to ignore."""
    kind = row["kind"]
    if kind in ("session", "weekly_all"):
        return kind
    model = (row.get("scope") or {}).get("model") if kind == "weekly_scoped" else None
    return from_plain(str, model["display_name"]).strip().lower() if model else None


def _reset_time(value: Any) -> datetime | None:
    """In UTC. None when in doubt."""
    try:
        return from_plain(datetime, value)
    except (ValueError, OverflowError):
        return None
