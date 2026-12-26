from datetime import timedelta

import pytest

from scout.core.state import Run, RunOutcome, RunReport
from scout.store import Store
from scout.store.runs import Runs
from tests.fakes import START

DONE, FAILED, INTERRUPTED = RunOutcome.DONE, RunOutcome.FAILED, RunOutcome.INTERRUPTED
EMPTY = RunReport()


def minutes(count: int):
    return START + timedelta(minutes=count)


@pytest.fixture
def runs(tmp_path) -> Runs:
    return Store.open(tmp_path / "scout.db").runs


def test_a_pass_from_start_to_end(runs):
    run = runs.start("sites", START)
    assert runs.latest() == [Run(run, "sites", START)]

    report = RunReport(found=12, new=3, opened=2, errors=("Le site exemple ne répond pas.",))
    runs.finish(run, DONE, report, minutes(5))
    assert runs.latest() == [Run(run, "sites", START, minutes(5), DONE, report)]


def test_the_latest_come_first(runs):
    ids = [runs.start("sites", minutes(n)) for n in range(4)]
    assert [run.id for run in runs.latest()] == ids[::-1]
    assert [run.id for run in runs.latest(limit=2)] == [ids[3], ids[2]]
    reading = runs.start("reading", minutes(60))
    assert [run.id for run in runs.latest(3, "sites")] == [ids[3], ids[2], ids[1]]
    assert [run.id for run in runs.latest(3, "reading")] == [reading]
    assert runs.latest(3, "mailbox") == []


def test_the_last_one_done_is_known_for_each_task(runs):
    assert runs.last_done_at("sites") is None
    for minute, (task, outcome) in enumerate(
        [("sites", DONE), ("sites", DONE), ("mailbox", DONE), ("sites", FAILED)]
    ):
        runs.finish(runs.start(task, minutes(minute)), outcome, EMPTY, minutes(minute))
    runs.start("sites", minutes(10))
    assert runs.last_done_at("sites") == minutes(1)
    assert runs.last_done_at("mailbox") == minutes(2)
    assert runs.last_done_at("captures") is None


def test_what_a_crash_left_open_is_closed(runs):
    done, open_one, open_two = (runs.start(task, START) for task in ("sites", "sites", "mailbox"))
    runs.finish(done, DONE, EMPTY, minutes(1))
    assert runs.close_interrupted(minutes(9)) == 2
    states = {run.id: (run.outcome, run.finished_at) for run in runs.latest()}
    assert states == {
        done: (DONE, minutes(1)),
        open_one: (INTERRUPTED, minutes(9)),
        open_two: (INTERRUPTED, minutes(9)),
    }
    assert runs.close_interrupted(minutes(10)) == 0


def test_old_passes_are_forgotten_except_the_last_one_done(runs):
    def add(task: str, minute: int, outcome: RunOutcome) -> int:
        run = runs.start(task, minutes(minute))
        runs.finish(run, outcome, EMPTY, minutes(minute))
        return run

    add("sites", 0, DONE)
    last_done = add("sites", 1, DONE)
    add("sites", 2, FAILED)
    still_open = runs.start("sites", minutes(3))
    last_done_of_another = add("mailbox", 3, DONE)
    add("captures", 3, FAILED)
    recent = add("sites", 4, FAILED)

    assert runs.forget_before(minutes(4)) == 3
    kept = {run.id for run in runs.latest()}
    assert kept == {last_done, still_open, last_done_of_another, recent}
    assert runs.forget_before(minutes(4)) == 0
