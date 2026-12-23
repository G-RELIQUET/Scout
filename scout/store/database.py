"""Opening, upgrading, reading and writing the SQLite file."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = Path(__file__).parent / "migrations"
WRITE_WAIT_SECONDS = 10.0


class Database:
    """One file, one connection per operation.

    The loop and the dashboard are two processes, and the dashboard answers from
    several threads: a shared connection would tie them together.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """One consistent view for the whole block, even while the loop writes.

        Rows are ``sqlite3.Row``. Writing is refused. SQLite errors come out as
        ``StoreError``, the cause attached.
        """
        raise NotImplementedError

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        """All or nothing: saved at the end of the block, undone by any exception.

        Takes the write lock at once, and waits up to ``WRITE_WAIT_SECONDS`` for
        another writer before ``StoreError``. Foreign keys are enforced. An
        exception raised by the caller comes out unchanged.
        """
        raise NotImplementedError


def upgrade(path: Path, migrations: Path = MIGRATIONS) -> None:
    """Create the database, or bring it to the latest version.

    Migrations are files named ``0001_word.sql``, applied in order. The number
    of the last one is kept in ``PRAGMA user_version``.

    - Each migration is applied whole or not at all.
    - Two processes starting together never apply the same one twice.
    - A database that already holds data is first copied next to itself, as
      ``scout.v0001.db`` for version 1.
    - The file is readable by the user only (0600, not on Windows).
    - ``StoreError`` tells the user what to do when the database comes from a
      newer Scout, is damaged, or can't be written.
    """
    raise NotImplementedError
