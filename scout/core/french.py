"""French wording of times and numbers, for the terminal and for messages.

Written by hand rather than with ``locale``, which depends on what each computer
has installed. A narrow no-break space (U+202F) goes before « % », « € » and
inside large numbers.
"""

from datetime import datetime, timedelta, tzinfo


def clock_time(moment: datetime, zone: tzinfo | None = None) -> str:
    """« 14 h 20 », « 9 h 05 », « 0 h 00 ». ``zone`` None: the computer's own."""
    raise NotImplementedError


def when(moment: datetime, now: datetime, zone: tzinfo | None = None) -> str:
    """The day and the time, as short as clarity allows.

    « aujourd'hui à 14 h 20 », « demain à 9 h 05 », « hier à 23 h 00 »,
    « vendredi 25 décembre à 23 h 00 », with the year only when it differs:
    « vendredi 1er janvier 2027 à 8 h 00 ». Days are counted in ``zone``.
    """
    raise NotImplementedError


def duration(length: timedelta) -> str:
    """« moins d'une minute », « 5 minutes », « 1 heure », « 2 h 05 », « 3 jours »."""
    raise NotImplementedError


def percent(value: int) -> str:
    """« 80 % »."""
    raise NotImplementedError


def number(value: float) -> str:
    """« 350 000 », « 92,5 ». At most two decimals, none when they are zero."""
    raise NotImplementedError


def euros(value: float) -> str:
    """« 350 000 € »."""
    raise NotImplementedError
