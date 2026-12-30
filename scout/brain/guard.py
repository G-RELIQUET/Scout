"""The guard of the user's plan: may Scout work right now, and may it call Claude?"""

from collections.abc import Callable, Collection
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
    stops_at: int | None = None  # with STOP: the percent that was reached
    problem: str | None = None  # with NO_CLAUDE: French, what to do


class Guard:
    """Reads the gauge again at every call. Keeps nothing between two calls.

    ``models``: the ones it lets work, those of the loop unless told otherwise.
    ``limits`` gives the settings with what the user has chosen since: asked at every call too.
    """

    def __init__(
        self,
        claude: Claude,
        settings: ClaudeSettings,
        clock: Clock,
        models: Collection[str] | None = None,
        *,
        limits: Callable[[ClaudeSettings], ClaudeSettings] = lambda settings: settings,
    ) -> None:
        self._claude = claude
        self._settings = settings
        self._clock = clock
        self._models = models or (settings.reading_model, settings.scoring_model)
        self._limits = limits

    async def check(self) -> Ruling:
        """Never raises for an expected problem: the answer is in the ruling.

        - A window at its threshold or above: ``STOP``. That goes for the 5-hour
          window, the week, and the week of one of its models. ``resume_at`` is
          the latest reset among the windows that stop it, None if one is unknown.
        - Command missing or too old, nobody signed in, no Claude subscription,
          server out of reach, report not understood: ``NO_CLAUDE``, each with its
          own ``problem``.
        - Otherwise ``GO``.
        """
        try:
            return self._judge(await self._read_gauge())
        except BrainError as error:
            return Ruling(permission=Permission.NO_CLAUDE, problem=str(error))

    async def _read_gauge(self) -> Gauge:
        """The gauge, or the ``BrainError`` that says what to fix."""
        try:
            return parse_usage(await self._claude.usage(), self._clock.now())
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
            raise

    def _judge(self, gauge: Gauge) -> Ruling:
        limits = self._limits(self._settings)
        weeks = [gauge.weekly]
        weeks += [week for name, week in gauge.weekly_by_model.items() if self._uses(name)]
        reached = [
            (week, PauseReason.WEEKLY_LIMIT, limits.weekly_max_percent)
            for week in weeks
            if week.percent >= limits.weekly_max_percent
        ]
        if gauge.five_hour.percent >= limits.five_hour_max_percent:
            reached.append(
                (gauge.five_hour, PauseReason.FIVE_HOUR_LIMIT, limits.five_hour_max_percent)
            )
        if not reached:
            return Ruling(permission=Permission.GO, gauge=gauge)
        # The last window to reset is the one Scout waits for. Without a time, it is the last.
        window, reason, percent = max(reached, key=lambda each: each[0].resets_at or _NEVER)
        return Ruling(
            permission=Permission.STOP,
            gauge=gauge,
            pause_reason=reason,
            resume_at=window.resets_at,
            stops_at=percent,
        )

    def _uses(self, name: str) -> bool:
        """« sonnet », « sonnet 5.6 » and « claude sonnet 5.6 » limit « claude-sonnet-5-6 »."""
        family = name.removeprefix("claude ").split()[0]
        return any(family in model.lower() for model in self._models)
