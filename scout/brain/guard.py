"""The 80 % guard: may Scout work right now, and may it call Claude?"""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from scout.brain.gauge import parse_usage
from scout.brain.runtime import SIGNED_OUT, Claude
from scout.core.clock import Clock
from scout.core.errors import BrainError, ClaudeSignedOutError, GaugeUnreadableError
from scout.core.settings import ClaudeSettings
from scout.core.state import Gauge, PauseReason

_NEVER = datetime.max.replace(tzinfo=UTC)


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

    def __init__(self, claude: Claude, settings: ClaudeSettings, clock: Clock) -> None:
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
        try:
            return self._judge(await self._read_gauge())
        except BrainError as error:
            return Ruling(permission=Permission.NO_CLAUDE, problem=str(error))

    async def _read_gauge(self) -> Gauge:
        """The gauge, or the ``BrainError`` that says what to fix."""
        text = ""
        try:
            text = await self._claude.usage()
            return parse_usage(text, self._clock.now())
        except GaugeUnreadableError:
            # Only a subscription has a gauge: the account is worth a look only without one.
            account = await self._claude.account()
            if not account.signed_in:
                raise ClaudeSignedOutError(SIGNED_OUT) from None
            if account.plan is None:
                raise BrainError(
                    "Claude Code n'est pas relié à un abonnement Claude, et Scout n'utilise rien"
                    " d'autre. Reliez un compte abonné avec la commande « scout login »."
                ) from None
            if "Estimated cost" in text:  # what someone without a subscription is shown
                raise GaugeUnreadableError(
                    "Claude Code répond à Scout comme si aucun compte n'était relié."
                    " Si ce message reste, mettez Scout à jour."
                ) from None
            raise

    def _judge(self, gauge: Gauge) -> Ruling:
        weeks = [gauge.weekly]
        weeks += [week for name, week in gauge.weekly_by_model.items() if self._uses(name)]
        reached = [
            (week, PauseReason.WEEKLY_LIMIT)
            for week in weeks
            if week.percent >= self._settings.weekly_max_percent
        ]
        if gauge.five_hour.percent >= self._settings.five_hour_max_percent:
            reached.append((gauge.five_hour, PauseReason.FIVE_HOUR_LIMIT))
        if not reached:
            return Ruling(permission=Permission.GO, gauge=gauge)
        # The last window to reset is the one Scout waits for. Without a time, it is the last.
        window, reason = max(reached, key=lambda each: each[0].resets_at or _NEVER)
        return Ruling(
            permission=Permission.STOP,
            gauge=gauge,
            pause_reason=reason,
            resume_at=window.resets_at,
        )

    def _uses(self, name: str) -> bool:
        """« sonnet » is in « sonnet » and in « claude-sonnet-5-6 »."""
        family = name.split()[0]  # « sonnet 5 » would limit « sonnet » too
        used = (self._settings.reading_model, self._settings.scoring_model)
        return any(family in model.lower() for model in used)
