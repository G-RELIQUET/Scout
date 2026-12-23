"""Time, behind an interface so that no test ever waits.

Everything inside Scout is aware UTC. Local time only exists on screen
(``scout.core.french``).
"""

import asyncio
from datetime import UTC, datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime:
        """The current time, aware, in UTC. Moves on while the computer sleeps."""
        ...

    async def sleep(self, seconds: float) -> None:
        """Wait. May end late after the computer slept: always compare ``now()``."""
        ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def to_text(moment: datetime) -> str:
    """Sortable text, to the second: ``2026-12-23T09:15:00Z``."""
    if moment.tzinfo is None:
        raise ValueError("a time without a zone can't be stored")
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_text(text: str) -> datetime:
    """The inverse of ``to_text``."""
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError(f"time without a zone: {text!r}")
    return moment.astimezone(UTC)
