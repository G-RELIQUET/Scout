"""The usage gauge: figures out of the text of ``/usage``."""

from datetime import datetime

from scout.core.state import Gauge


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
    percentage. Never guess: a wrong gauge would eat the user's own usage.
    """
    raise NotImplementedError
