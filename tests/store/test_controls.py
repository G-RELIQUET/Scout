from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from scout.core.state import Control, ControlKind
from scout.store import Store
from scout.store.controls import Controls
from tests.fakes import START

PAUSE, RESUME, CHANGED = ControlKind.PAUSE, ControlKind.RESUME, ControlKind.SEARCH_CHANGED
LATER = START + timedelta(minutes=1)


@pytest.fixture
def controls(tmp_path) -> Controls:
    return Store.open(tmp_path / "scout.db").controls


def test_a_request_waits_for_its_answer(controls):
    first = controls.ask(CHANGED, START, {"search_id": 3})
    second = controls.ask(PAUSE, START)
    assert controls.waiting() == [
        Control(first, CHANGED, {"search_id": 3}, START),
        Control(second, PAUSE, {}, START),
    ]

    controls.answer(first, "Recherche mise à jour.", LATER)
    assert [control.id for control in controls.waiting()] == [second]
    answered = Control(first, CHANGED, {"search_id": 3}, START, LATER, "Recherche mise à jour.")
    assert controls.get(first) == answered


def test_an_unknown_request(controls):
    assert controls.get(42) is None


def test_the_same_request_is_not_left_twice_in_a_row_while_it_waits(controls):
    first = controls.ask(CHANGED, START, {"search_id": 3, "why": "prix"})
    assert controls.ask(CHANGED, LATER, {"why": "prix", "search_id": 3}) == first
    assert controls.get(first).asked_at == START
    others = {
        controls.ask(CHANGED, LATER, {"search_id": 4, "why": "prix"}),
        controls.ask(CHANGED, LATER),
        controls.ask(RESUME, LATER),
    }
    assert len(others | {first}) == 4

    last = max(others)
    controls.answer(last, "Fait.", LATER)
    assert controls.ask(RESUME, LATER) not in {first, *others}


def test_the_last_word_of_the_user_counts(controls):
    """Paused, resumed, then paused again, while Scout was off."""
    for kind in (PAUSE, RESUME, PAUSE):
        controls.ask(kind, START)
    assert [control.kind for control in controls.waiting()] == [PAUSE, RESUME, PAUSE]


def test_two_clicks_at_once_leave_one_request(controls):
    with ThreadPoolExecutor(8) as threads:
        ids = set(threads.map(lambda _: controls.ask(PAUSE, START), range(16)))
    assert ids == {control.id for control in controls.waiting()}
    assert len(ids) == 1


def test_the_first_answer_stays(controls):
    control = controls.ask(PAUSE, START)
    controls.answer(control, "Scout est en pause.", START)
    controls.answer(control, "Trop tard.", LATER)
    assert controls.get(control).answer == "Scout est en pause."
    assert controls.get(control).answered_at == START


def test_only_old_answers_are_forgotten(controls):
    old, recent, waiting = (controls.ask(kind, START) for kind in (PAUSE, RESUME, CHANGED))
    controls.answer(old, "Fait.", START)
    controls.answer(recent, "Fait.", LATER)
    assert controls.forget_before(LATER) == 1
    assert controls.get(old) is None
    assert controls.get(recent) is not None
    assert controls.get(waiting) is not None
    assert controls.forget_before(LATER) == 0
