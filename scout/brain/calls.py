"""The only door to Claude for the rest of Scout."""

from collections.abc import Mapping
from typing import Any

from scout.brain.guard import Guard
from scout.brain.runtime import Claude
from scout.core.clock import Clock
from scout.store.brain_calls import BrainCalls


class Brain:
    """Guard, then call, then record. No other module calls ``Claude.ask``."""

    def __init__(self, claude: Claude, guard: Guard, calls: BrainCalls, clock: Clock) -> None:
        self._claude = claude
        self._guard = guard
        self._calls = calls
        self._clock = clock

    async def ask(
        self,
        task: str,
        prompt: str,
        *,
        system: str,
        schema: Mapping[str, Any],
        model: str,
        seconds: float = 120.0,
    ) -> Any:
        """Claude's answer, in the format of ``schema``.

        The gauge is read first. ``BudgetReachedError`` when the guard says
        ``STOP``, ``BrainError`` with its problem when it says ``NO_CLAUDE``: in
        both cases nothing is sent. A call that reached Claude is recorded with
        its tokens, failed or not, and never with its text.
        """
        raise NotImplementedError
