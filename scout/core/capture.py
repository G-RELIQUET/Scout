"""What the user sends: the page on the screen, by the extension, or a text pasted by hand."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from scout.core.listing import Channel


class CaptureStatus(StrEnum):
    WAITING = "waiting"  # read within the minute, or as soon as Claude can be asked
    READ = "read"
    FAILED = "failed"  # no home for sale in it, for the reason that ``problem`` gives


@dataclass(frozen=True, slots=True, kw_only=True)
class Capture:
    id: int
    channel: Channel  # EXTENSION or PASTE
    sent_at: datetime
    url: str | None = None  # of the page, without what follows « # »
    title: str = ""
    content: str = ""  # HTML from the extension, else plain text. Empty once it was read
    photos: tuple[str, ...] = ()  # those of the page, once only its words are left for Claude
    status: CaptureStatus = CaptureStatus.WAITING
    read_at: datetime | None = None
    for_claude: bool = False  # no rule could read it
    tries: int = 0  # how many times Claude was asked about it in vain
    listing_id: int | None = None  # what came of it
    problem: str | None = None  # French


@dataclass(frozen=True, slots=True, kw_only=True)
class Browser:
    """One that may send pages, and do nothing else."""

    id: int
    name: str  # « Chrome sur Mac »
    paired_at: datetime
    last_sent_at: datetime | None = None
