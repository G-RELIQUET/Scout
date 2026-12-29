"""How long a calculation may take, on whatever computer the tests run.

The limits of the tests were chosen on a recent computer. Those of GitHub are three times
slower, and eleven times at their worst: a limit missed there says nothing about Scout.
"""

import re
import statistics
import time

_WORK = "Maison de 120 m², 3 chambres et un jardin de 450 m². " * 2_000
_HERE = 0.022  # seconds of calculation for ``_work`` where the limits were chosen


def in_time(took: float, limit: float) -> None:
    """Fail when ``took`` is over ``limit``, given as many times more as this computer is slow.

    Both are seconds of calculation (``time.process_time``): on a busy computer, a program
    that waits for its turn looks slow by the clock.
    """
    __tracebackhide__ = True
    if took >= limit:  # most tests never need to know how slow the computer is
        allowed = limit * slowness()
        assert took < allowed, f"{took:.2f} s of calculation, {allowed:.2f} at most here"


def slowness() -> float:
    """How many times slower this computer is than the one of the limits, and never under one."""
    return max(1.0, statistics.median(_work() for _ in range(5)) / _HERE)


def _work() -> float:
    """What the readers of Scout do all day: look for words and figures, letter by letter."""
    began = time.process_time()
    for _ in range(3):
        re.findall(r"\d+(?: \d{3})*|\w+", _WORK)
        "".join(letter for letter in _WORK if letter.isalnum())
    return time.process_time() - began
