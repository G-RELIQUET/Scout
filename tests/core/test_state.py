import json
from dataclasses import replace
from datetime import timedelta

from scout.core.codec import from_plain, to_plain
from scout.core.settings import ClaudeSettings, Settings
from scout.core.state import (
    HEARTBEAT_LOST_AFTER,
    Gauge,
    LoopSnapshot,
    LoopStatus,
    PauseReason,
    Window,
)
from tests.fakes import START

SNAPSHOT = LoopSnapshot(
    status=LoopStatus.PAUSED,
    started_at=START,
    heartbeat_at=START,
    pause_reason=PauseReason.FIVE_HOUR_LIMIT,
    resume_at=START + timedelta(hours=2),
    working_on=("sites",),
    gauge=Gauge(
        five_hour=Window(83, START + timedelta(hours=2)),
        weekly=Window(41),
        read_at=START,
        weekly_by_model={"sonnet": Window(12)},
    ),
    settings=Settings(claude=ClaudeSettings(five_hour_max_percent=60)),
)


def test_the_state_of_the_loop_survives_json():
    assert from_plain(LoopSnapshot, json.loads(json.dumps(to_plain(SNAPSHOT)))) == SNAPSHOT


def test_silence_means_the_loop_is_gone():
    assert SNAPSHOT.is_alive(START + HEARTBEAT_LOST_AFTER - timedelta(seconds=1))
    assert not SNAPSHOT.is_alive(START + HEARTBEAT_LOST_AFTER)
    assert not replace(SNAPSHOT, status=LoopStatus.STOPPED).is_alive(START)


def test_a_sign_of_life_from_the_future_proves_nothing():
    """The clock of the computer was ahead, then put right."""
    assert SNAPSHOT.is_alive(START - timedelta(seconds=5))
    assert not SNAPSHOT.is_alive(START - HEARTBEAT_LOST_AFTER)
