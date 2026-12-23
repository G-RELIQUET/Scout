"""Expected problems, each with a message ready to be shown.

The message is one or two French sentences for someone who does not program:
what happened, then what to do. Technical detail goes to the log, never here.
"""


class ScoutError(Exception):
    """Base class. ``str(error)`` can be shown to the user as is."""


class SettingsError(ScoutError):
    """``scout.yaml`` holds a value Scout can't use."""


class CriteriaError(ScoutError):
    """A search is incomplete, contradictory or unreadable."""


class StoreError(ScoutError):
    """The database can't be opened, upgraded, read or written."""


class AlreadyRunningError(ScoutError):
    """Another loop already works on this data folder."""


class BrainError(ScoutError):
    """Claude can't be used right now. Collecting listings goes on."""


class ClaudeMissingError(BrainError):
    """The ``claude`` command isn't on this computer."""


class ClaudeSignedOutError(BrainError):
    """``claude`` is there, but nobody is signed in."""


class GaugeUnreadableError(BrainError):
    """The usage gauge gave no figure Scout understands."""


class BudgetReachedError(BrainError):
    """The guard refused the call: the user's own work comes first."""


class BrainReplyError(BrainError):
    """Claude gave no answer, or one outside the imposed format."""
