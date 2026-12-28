"""Opening, upgrading, reading and writing the SQLite file."""

import shutil
import sqlite3
import time
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager, suppress
from pathlib import Path
from typing import Any

from scout.core.codec import from_plain
from scout.core.errors import StoreError

MIGRATIONS = Path(__file__).parent / "migrations"
WRITE_WAIT_SECONDS = 10.0

_FULL = (
    "Le disque est plein : Scout ne peut plus rien enregistrer."
    " Libérez de la place, puis réessayez."
)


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
        with _session(self.path) as connection:
            connection.execute("PRAGMA query_only = ON")
            connection.execute("BEGIN")
            # A view starts with its first query: without this one, later than the block.
            connection.execute("SELECT 1 FROM sqlite_schema")
            yield connection

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        """All or nothing: saved at the end of the block, undone by any exception.

        Takes the write lock at once, and waits up to ``WRITE_WAIT_SECONDS`` for
        another writer before ``StoreError``. Foreign keys are enforced. An
        exception raised by the caller comes out unchanged.
        """
        with _session(self.path) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.execute("COMMIT")


def decode(kind: Any, value: Any) -> Any:
    """``from_plain`` for what the file holds.

    Changing the shape of what is kept as JSON takes a migration, like a table.
    """
    with unreadable():
        return from_plain(kind, value)


@contextmanager
def unreadable() -> Iterator[None]:
    """A ``ValueError`` met on the way tells the user that the file holds something else."""
    try:
        yield
    except ValueError as error:
        raise StoreError(
            "Une partie des données de Scout vient d'une autre version, et celle-ci ne sait"
            " pas la lire. Mettez Scout à jour, puis relancez-le."
        ) from error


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
    files = {int(file.name[:4]): file for file in migrations.glob("*.sql")}
    try:
        _make_private(path)
        with _session(path) as connection:
            if _version(connection, max(files)) < max(files):
                _turn_on_wal(connection)
                _migrate(connection, path, files)
    except OSError as error:
        raise StoreError(_no_access(path)) from error


def is_empty(path: Path) -> bool:
    """Whether nothing was ever saved: no file, or one that ``upgrade`` is still creating.

    Creates and changes nothing. ``StoreError`` when the file can't be read.
    """
    try:
        path.stat()
    except FileNotFoundError:
        return True
    except OSError as error:
        raise StoreError(_no_access(path)) from error
    with _session(path) as connection:
        (version,) = connection.execute("PRAGMA user_version").fetchone()
    return version == 0


def is_outdated(path: Path, migrations: Path = MIGRATIONS) -> bool:
    """Whether an earlier Scout wrote it, and ``upgrade`` has not brought it up to date."""
    latest = max(int(file.name[:4]) for file in migrations.glob("*.sql"))
    with _session(path) as connection:
        return _version(connection, latest) < latest


def _migrate(connection: sqlite3.Connection, path: Path, files: Mapping[int, Path]) -> None:
    """One transaction for all: if one fails, the previous Scout can still open the file."""
    latest = max(files)
    # With foreign keys on, rebuilding a table would empty those that point to it.
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("BEGIN IMMEDIATE")
    version = _version(connection, latest)  # another process may have just done the work
    if 0 < version < latest:
        _copy(path, version)
    for number in range(version + 1, latest + 1):
        for statement in _statements(files[number].read_text(encoding="utf-8")):
            connection.execute(statement)
    if connection.execute("PRAGMA foreign_key_check").fetchone():
        raise sqlite3.IntegrityError("a migration left a row that points to nothing")
    connection.execute(f"PRAGMA user_version = {latest}")
    connection.execute("COMMIT")


@contextmanager
def _session(path: Path) -> Iterator[sqlite3.Connection]:
    """A connection of one's own. What isn't committed at the end is undone."""
    # mode=rw: a missing file is an error, not a new and empty database.
    address = f"{path.absolute().as_uri()}?mode=rw"
    try:
        with closing(
            sqlite3.connect(address, uri=True, timeout=WRITE_WAIT_SECONDS, isolation_level=None)
        ) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA synchronous = NORMAL")
            # What is deleted leaves the file: a page that the user has sent, once it was read.
            connection.execute("PRAGMA secure_delete = ON")
            try:
                yield connection
            finally:
                # Closing isn't enough: an unfinished query would keep the lock.
                connection.rollback()
    except sqlite3.Error as error:
        raise StoreError(_explain(error, path)) from error


def _version(connection: sqlite3.Connection, latest: int) -> int:
    (version,) = connection.execute("PRAGMA user_version").fetchone()
    if version > latest:
        raise StoreError(
            "Les données de Scout viennent d'une version plus récente."
            " Mettez Scout à jour, puis relancez-le."
        )
    return version


def _turn_on_wal(connection: sqlite3.Connection) -> None:
    """Readers and the writer stop blocking each other. The file remembers it.

    SQLite waits for its turn everywhere but here: when two processes ask at the
    same moment, one is refused at once.
    """
    give_up = time.monotonic() + WRITE_WAIT_SECONDS
    while True:
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as error:
            if _code(error) != sqlite3.SQLITE_BUSY or time.monotonic() > give_up:
                raise
        time.sleep(0.01)


def _statements(script: str) -> Iterator[str]:
    """One by one: ``executescript`` would first commit the current transaction."""
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            yield statement
            statement = ""
    yield statement  # comments, or a last statement without its semicolon


def _copy(path: Path, version: int) -> None:
    copy = path.with_suffix(f".v{version:04}{path.suffix}")
    copy.unlink(missing_ok=True)  # left by an upgrade that failed: older than this one
    _make_private(copy)
    # A connection of its own: SQLite can't copy through the one that is writing.
    with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(copy)) as target:
        source.backup(target)


def _make_private(path: Path) -> None:
    """SQLite gives the same rights to the files it adds next to this one."""
    path.touch(mode=0o600)
    path.chmod(0o600)


def _code(error: sqlite3.Error) -> int:
    """The family of the error, without its variant. 0 when it isn't from SQLite itself."""
    return getattr(error, "sqlite_errorcode", 0) & 0xFF


def _explain(error: sqlite3.Error, path: Path) -> str:
    match _code(error):
        case sqlite3.SQLITE_BUSY | sqlite3.SQLITE_LOCKED | sqlite3.SQLITE_PROTOCOL:
            return (
                "Un autre programme utilise les données de Scout. Réessayez dans une minute ;"
                " si cela dure, redémarrez votre ordinateur."
            )
        case sqlite3.SQLITE_FULL:
            return _FULL
        case (
            sqlite3.SQLITE_CANTOPEN
            | sqlite3.SQLITE_READONLY
            | sqlite3.SQLITE_PERM
            | sqlite3.SQLITE_IOERR
        ):
            return _no_access(path)
        case sqlite3.SQLITE_CORRUPT | sqlite3.SQLITE_NOTADB:
            return (
                "Les données de Scout sont abîmées. Arrêtez Scout, puis remplacez le dossier"
                f" « {path.parent} » par une sauvegarde, ou renommez-le pour repartir de zéro."
            )
    return (
        "Scout n'a pas pu utiliser ses données, et rien n'a été modifié."
        " Relancez Scout ; si le problème revient, signalez-le."
    )


def _no_access(path: Path) -> str:
    """On a full disk, SQLite mostly complains that it can't open a file of its own."""
    with suppress(OSError):
        if shutil.disk_usage(path.parent).free < 1_000_000:
            return _FULL
    return (
        f"Scout n'a pas accès à ses données, dans le dossier « {path.parent} »."
        " Vérifiez que ce dossier existe et que vous avez le droit d'y écrire, puis réessayez."
    )
