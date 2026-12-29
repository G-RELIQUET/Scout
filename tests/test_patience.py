"""The limits of the slow tests follow the computer, and still catch what is slow."""

import pytest

from tests import patience


def test_a_quick_calculation_asks_nothing(monkeypatch):
    monkeypatch.setattr(patience, "slowness", lambda: pytest.fail("measured for nothing"))
    patience.in_time(1.9, 2)


def test_a_slow_computer_is_given_more_time(monkeypatch):
    monkeypatch.setattr(patience, "slowness", lambda: 3.0)
    patience.in_time(5.9, 2)
    with pytest.raises(AssertionError, match=r"6\.10 s of calculation, 6\.00 at most here"):
        patience.in_time(6.1, 2)


def test_a_fast_computer_is_not_given_less(monkeypatch):
    monkeypatch.setattr(patience, "_work", lambda: patience._HERE / 4)
    assert patience.slowness() == 1


def test_the_slowness_is_that_of_most_tries(monkeypatch):
    tries = iter([1, 3, 3, 3, 90])
    monkeypatch.setattr(patience, "_work", lambda: patience._HERE * next(tries))
    assert patience.slowness() == pytest.approx(3)
