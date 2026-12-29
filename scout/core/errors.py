"""Expected problems, each with a message ready to be shown.

The message is one or two French sentences for someone who does not program:
what happened, then what to do. Technical detail goes to the log, never here.
"""

from collections.abc import Sequence
from dataclasses import dataclass

TRIES_AGAIN = "Scout réessaiera tout seul."
"""True of the loop, which goes on. Not told to who waits for an answer in front of a page."""


class ScoutError(Exception):
    """Base class. ``str(error)`` can be shown to the user as is."""


class SettingsError(ScoutError):
    """``scout.yaml`` holds a value Scout can't use."""


@dataclass(frozen=True, slots=True)
class ToFix:
    """One thing to fix in what the user has written."""

    key: str  # the criterion, or « name » for that of the search. Else the field: « server »
    text: str  # French, to be shown as it is


class CriteriaError(ScoutError):
    """A search is incomplete, contradictory or unreadable."""

    def __init__(self, message: str, problems: Sequence[ToFix] = ()) -> None:
        super().__init__(message)
        self.problems = tuple(problems)  # none when the message says it all


class StoreError(ScoutError):
    """The database can't be opened, upgraded, read or written."""


class SortedAlreadyError(StoreError):
    """This home was put with another one, that the user has sorted: their page is too old."""


class AlreadyRunningError(ScoutError):
    """Another one already works on this data folder."""


class DashboardError(ScoutError):
    """The dashboard can't start."""


class BrainError(ScoutError):
    """Claude can't be used right now. Collecting listings goes on."""


class ClaudeMissingError(BrainError):
    """The ``claude`` command isn't on this computer."""


class ClaudeSignedOutError(BrainError):
    """``claude`` is there, but nobody is signed in."""


class GaugeUnreadableError(BrainError):
    """The usage gauge gave no figure Scout understands."""


class NotNowError(BrainError):
    """The guard turned the question down. Nothing was sent, and who asked is not to blame."""


class BudgetReachedError(NotNowError):
    """A limit is reached: the user's own work comes first."""


class BrainReplyError(BrainError):
    """Claude gave no answer, or one outside the imposed format."""


class MailboxError(ScoutError):
    """The mailbox of the alerts can't be read, or its address can't be used."""

    def __init__(self, message: str, field: str = "") -> None:
        super().__init__(message)
        self.field = field  # what the user has to write again: « address », « server »


class MailboxRefusedError(MailboxError):
    """It said no: the password, or the right to come in. Never insist: it would be locked."""


class MailboxUnreachableError(MailboxError):
    """No answer. Worth another try at the next pass."""


class VaultError(ScoutError):
    """The keychain of the computer can't be used."""


class VaultClosedError(VaultError):
    """Not now, and nobody has refused anything. Worth another try at the next pass."""


class CaptureError(ScoutError):
    """No listing comes out of what the user has sent. The message says why."""


class NoticeError(ScoutError):
    """The computer does not show the notices of Scout. The message says why."""


class SourceError(ScoutError):
    """One site can't be read for now. The others go on."""


class SiteRefusedError(SourceError):
    """The site said no. Never insist: Scout leaves it alone for a while."""


class SiteUnreachableError(SourceError):
    """No answer, or a failure on the site's side. Worth another try at the next pass."""


class SiteBrokenError(SiteUnreachableError):
    """The second case: it did answer, so the user's own connection works."""


class SiteChangedError(SourceError):
    """The site answers, but Scout no longer understands it."""


class PageClosedError(SourceError):
    """``robots.txt`` asks robots not to open this address, or Scout never opens its site."""


class PageGoneError(SourceError):
    """There is no such page any more: 404, 410, or sent to another one."""


class SoldError(PageGoneError):
    """The page is there, and it is the one that says so: sold, under offer, withdrawn."""


class NoHomeError(PageGoneError):
    """The page is there, and it is no home for sale: a rental, a garage, a shop, a plan."""


class DailyLimitError(SourceError):
    """Enough pages of this site for one day. The others wait for tomorrow."""
