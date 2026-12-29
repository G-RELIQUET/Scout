"""SQLite database: schema, migrations, reads and writes.

The only module allowed to open the database, and the only point of contact
between ``scout.search`` and ``scout.dashboard``.
"""

from pathlib import Path

from scout.core.errors import StoreError
from scout.store.agencies import Agencies
from scout.store.board import Board
from scout.store.brain_calls import BrainCalls
from scout.store.captures import Browsers, Captures
from scout.store.controls import Controls
from scout.store.database import Database, is_empty, is_outdated, upgrade
from scout.store.decisions import Decisions
from scout.store.drops import Drops
from scout.store.homes import Homes
from scout.store.limits import Limits
from scout.store.listings import Listings
from scout.store.loop_state import LoopState
from scout.store.mailbox import Mailboxes
from scout.store.matches import Matches
from scout.store.notices import Notices
from scout.store.opinions import Opinions
from scout.store.public import PublicAnswers
from scout.store.requests import Requests
from scout.store.runs import Runs
from scout.store.searches import Searches
from scout.store.sources import Sources
from scout.store.town_pages import TownPages
from scout.store.updates import Updates


class Store:
    """Everything Scout remembers. Safe to use from several threads and processes."""

    def __init__(self, database: Database) -> None:
        self.searches = Searches(database)
        self.sources = Sources(database)
        self.agencies = Agencies(database)
        self.requests = Requests(database)
        self.town_pages = TownPages(database)
        self.captures = Captures(database)
        self.browsers = Browsers(database)
        self.mailbox = Mailboxes(database)
        self.listings = Listings(database)
        self.homes = Homes(database)
        self.drops = Drops(database)
        self.notices = Notices(database)
        self.updates = Updates(database)
        self.opinions = Opinions(database)
        self.public = PublicAnswers(database)
        self.matches = Matches(database)
        self.decisions = Decisions(database)
        self.board = Board(database)
        self.controls = Controls(database)
        self.limits = Limits(database)
        self.loop = LoopState(database)
        self.runs = Runs(database)
        self.brain_calls = BrainCalls(database)

    @classmethod
    def open(cls, path: Path, *, loop_is_running: bool = False) -> "Store":
        """Create or upgrade the database, then give access to it.

        For whoever opens it beside the loop, ``loop_is_running`` says whether there
        is one: a loop of an earlier Scout can't work on a database that changes
        under it. ``StoreError`` then says to stop it first.
        """
        if loop_is_running and not is_empty(path) and is_outdated(path):
            raise StoreError(
                "Scout a été mis à jour, mais sa version précédente tourne encore."
                " Arrêtez-la avec Ctrl-C, relancez Scout, puis recommencez."
            )
        upgrade(path)
        return cls(Database(path))

    @classmethod
    def existing(cls, path: Path) -> "Store | None":
        """For whoever only looks: creates and upgrades nothing. None when there is no data yet."""
        if is_empty(path):
            return None
        if is_outdated(path):
            raise StoreError(
                "Scout a été mis à jour, mais pas encore ses données. Pour qu'il s'en occupe,"
                " relancez-le : scout stop, puis scout start"
            )
        return cls(Database(path))

    def waits_for_claude(self) -> bool:
        """Whether a page sent by the user, an alert or a listing is still to be read, two
        listings to be told apart, or a home to be weighed for an active search."""
        return bool(
            self.captures.waiting(1, for_claude=True)
            or self.mailbox.waiting(1)
            or self.listings.unread(1)
            or self.homes.doubts(1)
        ) or any(
            self.matches.unweighed(search.id, 1) for search in self.searches.all(active_only=True)
        )
