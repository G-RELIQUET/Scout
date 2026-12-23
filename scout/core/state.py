"""What the loop, the gauge and the dashboard tell each other."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from scout.core.settings import Settings


@dataclass(frozen=True, slots=True)
class Window:
    """One usage limit of the user's plan."""

    percent: int  # used so far, 0 to 100 and sometimes above
    resets_at: datetime | None = None  # None when Claude gives no time


@dataclass(frozen=True, slots=True)
class Gauge:
    """The user's whole usage, Scout's share and their own work together."""

    five_hour: Window
    weekly: Window  # all models
    read_at: datetime
    weekly_by_model: Mapping[str, Window] = field(default_factory=dict)  # "sonnet" -> …


class LoopStatus(StrEnum):
    RUNNING = "running"  # working, or waiting for the next pass
    PAUSED = "paused"
    STOPPED = "stopped"


class PauseReason(StrEnum):
    FIVE_HOUR_LIMIT = "five_hour_limit"
    WEEKLY_LIMIT = "weekly_limit"
    USER = "user"


HEARTBEAT_LOST_AFTER = timedelta(seconds=90)


@dataclass(frozen=True, slots=True, kw_only=True)
class LoopSnapshot:
    """The state of the loop, written at every beat and read by everyone else."""

    status: LoopStatus
    started_at: datetime
    heartbeat_at: datetime
    pause_reason: PauseReason | None = None
    resume_at: datetime | None = None  # None during a user pause
    working_on: tuple[str, ...] = ()  # names of the tasks being run
    next_pass_at: datetime | None = None
    gauge: Gauge | None = None
    brain_problem: str | None = None  # French: why Claude isn't used at the moment
    settings: Settings | None = None  # it runs with these, ``scout.yaml`` may have changed since

    def is_alive(self, now: datetime) -> bool:
        """False once stopped, or when the beats ended without a goodbye."""
        silence = abs(now - self.heartbeat_at)  # the computer may have had a wrong time
        return self.status is not LoopStatus.STOPPED and silence < HEARTBEAT_LOST_AFTER


class ControlKind(StrEnum):
    """What the dashboard may ask of the loop. None of them lifts the 80 % stop."""

    PAUSE = "pause"
    RESUME = "resume"
    RUN_NOW = "run_now"
    SEARCH_CHANGED = "search_changed"  # answered from milestone 2
    TEST_MAILBOX = "test_mailbox"  # answered from milestone 5


@dataclass(frozen=True, slots=True)
class Control:
    id: int
    kind: ControlKind
    payload: Mapping[str, Any]
    asked_at: datetime
    answered_at: datetime | None = None
    answer: str | None = None  # French, shown where the user asked


class RunOutcome(StrEnum):
    DONE = "done"
    FAILED = "failed"
    INTERRUPTED = "interrupted"  # stop, pause, limit, or a crash found at start
    TOO_LONG = "too_long"


@dataclass(frozen=True, slots=True)
class RunReport:
    """What one pass did."""

    found: int = 0
    new: int = 0
    opened: int = 0
    errors: tuple[str, ...] = ()  # French sentences


@dataclass(frozen=True, slots=True)
class Run:
    id: int
    task: str
    started_at: datetime
    finished_at: datetime | None = None
    outcome: RunOutcome | None = None
    report: RunReport = field(default_factory=RunReport)


@dataclass(frozen=True, slots=True, kw_only=True)
class BrainCall:
    """One call to Claude, for the usage page. Never holds the prompt or the reply."""

    task: str
    model: str
    input_tokens: int | None  # None when Claude said nothing of it: unknown isn't 0
    output_tokens: int | None
    duration_ms: int
    succeeded: bool
