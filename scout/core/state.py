"""What the loop, the gauge and the dashboard tell each other."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from scout.core.listing import Kind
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


class TaskName(StrEnum):
    """What the loop does, as the journal and the loop itself write it."""

    SITES = "sites"  # looks for listings
    READING = "reading"  # has Claude read them, and weigh them
    AGENCIES = "agencies"  # goes round the sites of the local agencies
    MAILBOX = "mailbox"  # reads the alerts that the big sites have sent
    CAPTURES = "captures"  # reads what the user sends
    PUBLIC = "public"  # asks the public services
    NOTICES = "notices"  # tells the user that something is worth a look
    UPDATES = "updates"  # looks for a newer Scout


HEARTBEAT_LOST_AFTER = timedelta(seconds=90)


@dataclass(frozen=True, slots=True, kw_only=True)
class LoopSnapshot:
    """The state of the loop, written at every beat and read by everyone else."""

    status: LoopStatus
    started_at: datetime
    heartbeat_at: datetime
    pause_reason: PauseReason | None = None
    resume_at: datetime | None = None  # None during a user pause
    stops_at: int | None = None  # the percent that was reached, during a pause for a limit
    working_on: tuple[str, ...] = ()  # ``TaskName`` of those being run
    next_pass_at: datetime | None = None
    gauge: Gauge | None = None
    brain_problem: str | None = None  # French: why Claude isn't used at the moment
    settings: Settings | None = None  # it runs with these, ``scout.yaml`` may have changed since

    def is_alive(self, now: datetime) -> bool:
        """False once stopped, or when the beats ended without a goodbye."""
        silence = abs(now - self.heartbeat_at)  # the computer may have had a wrong time
        return self.status is not LoopStatus.STOPPED and silence < HEARTBEAT_LOST_AFTER


class ControlKind(StrEnum):
    """What the dashboard may ask of the loop. Only another limit lifts the stop at a limit."""

    PAUSE = "pause"
    RESUME = "resume"
    RUN_NOW = "run_now"
    SEARCH_CHANGED = "search_changed"
    HOMES_CHANGED = "homes_changed"  # the user has separated listings, or put them back together
    LIMITS_CHANGED = "limits_changed"  # the user lets Scout go further into their plan, or less
    TEST_MAILBOX = "test_mailbox"  # the user has just connected it, and waits for an answer
    UNKNOWN = "unknown"  # asked by a newer Scout. Never asked by this one

    @classmethod
    def _missing_(cls, value: object) -> "ControlKind | None":
        """A request that can't be read would block all those behind it."""
        return cls.UNKNOWN if isinstance(value, str) else None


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
    joined: int = 0  # listings found to be about a home that Scout already had
    read: int = 0  # descriptions read by Claude
    weighed: int = 0  # homes that got its sentence
    asked: int = 0  # questions that the public services answered
    errors: tuple[str, ...] = ()  # French sentences


@dataclass(frozen=True, slots=True)
class Run:
    id: int
    task: str  # ``TaskName``, or one of another version of Scout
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


class SourceStatus(StrEnum):
    NEW = "new"  # not surveyed yet
    WORKING = "working"
    PAUSED = "paused"  # the site refused: left alone until ``paused_until``
    UNREACHABLE = "unreachable"  # no answer: tried again at the next pass, or when it asks to
    CHANGED = "changed"  # Scout no longer understands it


class Texts(StrEnum):
    """What a site lets be done with its texts, by the signals of its ``robots.txt``.

    Its listings are read and shown in all cases, with what their fields say.
    """

    FREE = "free"  # it asks for nothing
    NOT_BY_AI = "not_by_ai"  # none is given to Claude
    EXTRACT = "extract"  # nor shown whole: the first lines, one photo, and the link


@dataclass(frozen=True, slots=True, kw_only=True)
class SourceInfo:
    """A site that this version of Scout can read."""

    key: str  # "safti", also the ``source`` of its listings
    label: str  # "Safti"
    home: str  # "https://www.safti.fr"
    kinds: frozenset[Kind]  # what it publishes, so that a gap is shown


@dataclass(frozen=True, slots=True, kw_only=True)
class SourceState:
    """How a site is doing. A site in trouble is shown as such, never as an empty one."""

    info: SourceInfo
    enabled: bool = True  # the user's choice
    status: SourceStatus = SourceStatus.NEW
    problem: str | None = None  # French, shown after its name: « Ce site ne répond pas. »
    paused_until: datetime | None = None
    refusals: int = 0  # in a row
    unreadable: int = 0  # pages in a row that Scout could not read
    tried_at: datetime | None = None
    surveyed_at: datetime | None = None  # its last complete survey
    listed: int | None = None  # sale listings in its whole list then
    unplaced: int | None = None  # those whose town Scout did not recognise: never looked at
    texts: Texts = Texts.FREE  # as its ``robots.txt`` said the last time


class RequestPurpose(StrEnum):
    ROBOTS = "robots"
    LIST = "list"  # a file that lists the listings
    RESULTS = "results"  # a page of results: the listings of a town, or a part of them all
    PAGE = "page"  # the page of a listing


PAGES = frozenset({RequestPurpose.RESULTS, RequestPurpose.PAGE})
"""What a site makes for people to read. The only requests that count in the daily limit."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Request:
    """One request sent to a site."""

    id: int
    site: str  # the key of its source
    purpose: RequestPurpose
    url: str
    sent_at: datetime
    ended_at: datetime | None = None  # None while it goes on, or cut by a stop
    status: int | None = None  # the HTTP code. None: no answer
