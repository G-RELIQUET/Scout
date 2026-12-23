"""The user's searches."""

from datetime import datetime

from scout.core.criteria import Search
from scout.store.database import Database


class Searches:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, search: Search, now: datetime) -> Search:
        """Create it when ``search.id`` is None, else replace it. Returns it with its id.

        ``CriteriaError`` with the first of ``search.problems()`` when it can't
        run, or when the id no longer exists.
        """
        raise NotImplementedError

    def get(self, search_id: int) -> Search | None:
        raise NotImplementedError

    def all(self, *, active_only: bool = False) -> list[Search]:
        """In the order they were created."""
        raise NotImplementedError

    def delete(self, search_id: int) -> None:
        """Its matches go with it. Listings and the user's decisions stay."""
        raise NotImplementedError
