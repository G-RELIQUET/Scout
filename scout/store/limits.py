"""How far Scout may go into the Claude plan of the user, as they set it in « État »."""

from dataclasses import replace

from scout.core.settings import ClaudeSettings
from scout.store.database import Database


class Limits:
    def __init__(self, database: Database) -> None:
        self._database = database

    def chosen(self) -> dict[str, int]:
        """By the name of its setting. Empty when the user has left them as they were."""
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT five_hour_max_percent, weekly_max_percent FROM limits"
            ).fetchone()
        return {name: row[name] for name in row.keys() if row[name] is not None} if row else {}  # noqa: SIM118, a row gives its values

    def applied(self, settings: ClaudeSettings) -> ClaudeSettings:
        """What is chosen on the page comes before ``scout.yaml``."""
        return replace(settings, **self.chosen())

    def choose(
        self, *, five_hour_max_percent: int | None = None, weekly_max_percent: int | None = None
    ) -> None:
        """The one that is not given stays as it is: another tab may have just set it."""
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO limits (id, five_hour_max_percent, weekly_max_percent)"
                " VALUES (1, ?1, ?2) ON CONFLICT DO UPDATE SET"
                " five_hour_max_percent = coalesce(?1, five_hour_max_percent),"
                " weekly_max_percent = coalesce(?2, weekly_max_percent)",
                (five_hour_max_percent, weekly_max_percent),
            )
