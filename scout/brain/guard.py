"""The 80 % guard: may Scout work right now, and may it call Claude?"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from scout.brain.runtime import Claude
from scout.core.clock import Clock
from scout.core.settings import ClaudeSettings
from scout.core.state import Gauge, PauseReason


class Permission(StrEnum):
    GO = "go"
    NO_CLAUDE = "no_claude"  # collecting goes on, listings wait to be read
    STOP = "stop"  # a limit is reached: the whole loop stops


@dataclass(frozen=True, slots=True, kw_only=True)
class Ruling:
    permission: Permission
    gauge: Gauge | None = None  # None when it could not be read
    pause_reason: PauseReason | None = None  # with STOP
    resume_at: datetime | None = None  # with STOP, None when Claude gives no time
    problem: str | None = None  # with NO_CLAUDE: French, what to do


class Guard:
    """Reads the gauge again at every call. Keeps nothing between two calls."""

    def __init__(self, claude: Claude | None, settings: ClaudeSettings, clock: Clock) -> None:
        """``claude`` is None when the command isn't on this computer."""
        self._claude = claude
        self._settings = settings
        self._clock = clock

    async def check(self) -> Ruling:
        """Never raises for an expected problem: the answer is in the ruling.

        - A window at its threshold or above: ``STOP``. That goes for the 5-hour
          window, the week, and the week of a model Scout uses. ``resume_at`` is
          the latest reset among the windows that stop it, None if one is unknown.
        - Command missing, nobody signed in, no Claude subscription, gauge
          unreadable: ``NO_CLAUDE``, each with its own ``problem``.
        - Signed in, yet ``/usage`` answers as if signed out: the announced change
          of ``claude -p`` towards ``--bare`` has happened. ``NO_CLAUDE``, and the
          problem says to update Scout.
        - Otherwise ``GO``.
        """
        raise NotImplementedError
