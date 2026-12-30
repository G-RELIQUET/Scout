"""French wording of times, numbers and names, for the terminal and for messages.

Written by hand rather than with ``locale``, which depends on what each computer
has installed. A narrow no-break space (U+202F) goes before « % », « € » and
inside large numbers, a wider one (U+00A0) inside a time and before « minutes »:
a line never ends in the middle.
"""

import re
import unicodedata
from datetime import date, datetime, timedelta, tzinfo

from scout.core.errors import TRIES_AGAIN

_NARROW = "\u202f"
_WIDE = "\u00a0"
_LIGATURES = {"œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE"}
_BETWEEN_WORDS = re.compile(r"[\W_]+")
_NAMES = ("Scout ", "Gmail ", "GMX ", "La Poste ", "Orange ", "Yahoo ")
"""A problem may begin with one of these: it keeps its capital."""
_NEAR = {-1: "hier", 0: "aujourd'hui", 1: "demain"}
_DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
_MONTHS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)


def clock_time(moment: datetime, zone: tzinfo | None = None) -> str:
    """« 14 h 20 », « 9 h 05 », « 0 h 00 ». ``zone`` None: the computer's own."""
    local = moment.astimezone(zone)
    return f"{local.hour}{_WIDE}h{_WIDE}{local.minute:02}"


def when(moment: datetime, now: datetime, zone: tzinfo | None = None) -> str:
    """The day and the time, as short as clarity allows.

    « aujourd'hui à 14 h 20 », « demain à 9 h 05 », « hier à 23 h 00 »,
    « vendredi 25 décembre à 23 h 00 », with the year only when it differs:
    « vendredi 1er janvier 2027 à 8 h 00 ». Days are counted in ``zone``.
    """
    that, today = moment.astimezone(zone).date(), now.astimezone(zone).date()
    day = _NEAR.get((that - today).days)
    if day is None:
        day = f"{_DAYS[that.weekday()]} {day_of(that)}"
        if that.year == today.year:
            day = day.removesuffix(f" {that.year}")
    return f"{day} à {clock_time(moment, zone)}"


def day_of(day: date) -> str:
    """« 5 janvier 2027 », « 1er mai 2027 »."""
    return f"{'1er' if day.day == 1 else day.day} {month_of(day)}"


def month_of(day: date) -> str:
    """« juin 2026 »."""
    return f"{_MONTHS[day.month - 1]} {day.year}"


def duration(length: timedelta) -> str:
    """« moins d'une minute », « 5 minutes », « 1 heure », « 2 h 05 », « 3 jours »."""
    minutes = length // timedelta(minutes=1)
    if minutes < 1:
        return "moins d'une minute"
    hours, minutes = divmod(minutes, 60)
    if hours < 1:
        return _count(minutes, "minute")
    if hours < 24:
        return f"{hours}{_WIDE}h{_WIDE}{minutes:02}" if minutes else _count(hours, "heure")
    return _count(hours // 24, "jour")


def in_short(minutes: int) -> str:
    """« 20 min », « 1 h », « 1 h 15 »."""
    hours, left = divmod(minutes, 60)
    if not hours:
        return f"{left}{_WIDE}min"
    return f"{hours}{_WIDE}h{_WIDE}{left:02}" if left else f"{hours}{_WIDE}h"


def percent(value: float) -> str:
    """« 80 % », « 2,5 % »."""
    return measure(value, "%")


def limit_reached(over_the_week: bool, stops_at: int | None) -> str:
    """Why Scout waits. The caller ends the sentence. ``stops_at``: None when it is not known."""
    limit = "sa limite de la semaine" if over_the_week else "sa limite de 5 heures"
    reached = f"a atteint {percent(stops_at)} de" if stops_at else "a presque atteint"
    return f"Votre abonnement Claude {reached} {limit}, et Scout vous laisse le reste"


def number(value: float) -> str:
    """« 350 000 », « 92,5 ». At most two decimals, none when they are zero."""
    return _two_decimals(value).rstrip("0").rstrip(",")


def measure(value: float, unit: str) -> str:
    """« 92 m² », « 12,5 km »."""
    return f"{number(value)}{_NARROW}{unit}"


def euros(value: float) -> str:
    """« 350 000 € »."""
    return f"{_two_decimals(value).removesuffix(',00')}{_NARROW}€"


def about(name: str, sentence: str) -> str:
    """« Safti : ce site ne répond pas. » Only a name keeps its capital after a colon."""
    is_named = sentence.startswith(_NAMES)
    return f"{name} : {sentence if is_named else sentence[:1].lower() + sentence[1:]}"


def without_promise(text: str) -> str:
    """What to say of a Scout that is stopped, or on a pause: it tries nothing by itself."""
    return text.replace(f" {TRIES_AGAIN}", "")


def bare(text: str) -> str:
    """The words alone, to compare names: « L'Haÿ-les-Roses » gives « l hay les roses ».

    Lower case, no accents, and one space for whatever is neither a letter nor a digit.
    """
    for ligature, letters in _LIGATURES.items():  # ten times faster than ``translate``
        text = text.replace(ligature, letters)
    words = _BETWEEN_WORDS.sub(" ", unicodedata.normalize("NFKC", text))
    plain = unicodedata.normalize("NFKD", words).encode("ascii", "ignore").decode("ascii")
    return plain.lower().strip()


def _count(count: int, word: str) -> str:
    return f"{count}{_WIDE}{word}{'s' if count > 1 else ''}"


def _two_decimals(value: float) -> str:
    return f"{value:z,.2f}".replace(",", _NARROW).replace(".", ",")
