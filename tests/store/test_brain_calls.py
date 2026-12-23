from dataclasses import replace
from datetime import timedelta

from scout.core.state import BrainCall
from scout.store import Store
from tests.fakes import START

READING = BrainCall(
    task="read",
    model="claude-exemple-1",
    input_tokens=1200,
    output_tokens=340,
    duration_ms=5100,
    succeeded=True,
)


def test_calls_come_back_oldest_first_from_the_asked_moment(tmp_path):
    calls = Store.open(tmp_path / "scout.db").brain_calls
    assert calls.since(START) == []

    failed = replace(READING, task="score", input_tokens=0, output_tokens=None, succeeded=False)
    calls.record(READING, START)
    calls.record(failed, START + timedelta(hours=5))
    calls.record(READING, START + timedelta(hours=5))
    assert calls.since(START) == [READING, failed, READING]
    assert calls.since(START + timedelta(hours=5)) == [failed, READING]
    assert calls.since(START + timedelta(hours=6)) == []
