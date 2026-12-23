from dataclasses import replace
from datetime import timedelta

import pytest

from scout.core.errors import StoreError
from scout.core.state import Gauge, LoopSnapshot, LoopStatus, PauseReason, Window
from scout.store import Store
from scout.store.database import Database
from tests.fakes import START

RUNNING = LoopSnapshot(status=LoopStatus.RUNNING, started_at=START, heartbeat_at=START)
PAUSED = replace(
    RUNNING,
    status=LoopStatus.PAUSED,
    heartbeat_at=START + timedelta(seconds=10),
    pause_reason=PauseReason.FIVE_HOUR_LIMIT,
    resume_at=START + timedelta(hours=2),
    working_on=("sites",),
    gauge=Gauge(
        five_hour=Window(83, START + timedelta(hours=2)),
        weekly=Window(41),
        read_at=START,
        weekly_by_model={"sonnet": Window(12)},
    ),
    brain_problem="Connectez-vous à Claude.",
)


def test_only_the_last_sign_of_life_is_kept(tmp_path):
    loop = Store.open(tmp_path / "scout.db").loop
    assert loop.read() is None, "the loop has never run"
    for snapshot in (RUNNING, PAUSED, RUNNING):
        loop.save(snapshot)
        assert loop.read() == snapshot


def test_it_outlives_the_loop(tmp_path):
    Store.open(tmp_path / "scout.db").loop.save(PAUSED)
    assert Store.open(tmp_path / "scout.db").loop.read() == PAUSED


def test_a_state_written_by_another_version_is_a_clear_error(tmp_path):
    store = Store.open(tmp_path / "scout.db")
    with Database(tmp_path / "scout.db").write() as connection:
        connection.execute('INSERT INTO loop_state VALUES (1, \'{"mood": "happy"}\')')
    with pytest.raises(StoreError):
        store.loop.read()


def test_the_pause_of_the_user_is_known_whichever_version_wrote_the_rest(tmp_path):
    loop = Store.open(tmp_path / "scout.db").loop
    assert not loop.user_paused(), "the loop has never run"
    loop.save(PAUSED)
    assert not loop.user_paused(), "a limit of Claude is not the user's pause"
    loop.save(replace(PAUSED, pause_reason=PauseReason.USER))
    with Database(tmp_path / "scout.db").write() as connection:
        connection.execute("UPDATE loop_state SET snapshot = json_set(snapshot, '$.mood', 'happy')")
    assert loop.user_paused()
