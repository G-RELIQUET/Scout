"""Requests left by the dashboard for the loop."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from scout.core.state import Control, ControlKind
from scout.store.database import Database


class Controls:
    def __init__(self, database: Database) -> None:
        self._database = database

    def ask(
        self, kind: ControlKind, now: datetime, payload: Mapping[str, Any] | None = None
    ) -> int:
        """Leave a request and return its id.

        The same kind and payload still waiting is not left twice: its id comes back.
        """
        raise NotImplementedError

    def waiting(self) -> list[Control]:
        """Unanswered requests, oldest first."""
        raise NotImplementedError

    def answer(self, control_id: int, answer: str, now: datetime) -> None:
        """Close a request. Already closed: the first answer stays."""
        raise NotImplementedError

    def get(self, control_id: int) -> Control | None:
        raise NotImplementedError

    def forget_before(self, moment: datetime) -> int:
        """Delete requests answered before ``moment``. Returns how many."""
        raise NotImplementedError
