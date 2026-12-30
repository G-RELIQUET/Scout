"""The file itself: opening it, upgrading it, sharing it between processes."""

import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from scout.core.decision import Choice, Decision, Refusal
from scout.core.errors import StoreError
from scout.core.pairs import Comparison, Judge, Likeness
from scout.store import Store
from scout.store.database import MIGRATIONS, Database, is_empty, is_outdated, upgrade
from scout.store.decisions import read_decision
from tests.fakes import START

ROOT = Path(__file__).parents[2]

COUNTER = """
CREATE TABLE counter (n INTEGER NOT NULL) STRICT;
INSERT INTO counter VALUES (0);
"""
FAMILY = """
CREATE TABLE parents (id INTEGER PRIMARY KEY) STRICT;
CREATE TABLE children (
    parent_id INTEGER NOT NULL REFERENCES parents (id) ON DELETE CASCADE
) STRICT;
INSERT INTO parents VALUES (1);
INSERT INTO children VALUES (1);
"""


def migrations(folder: Path, *scripts: str) -> Path:
    folder.mkdir(exist_ok=True)
    for number, script in enumerate(scripts, 1):
        (folder / f"{number:04}_step.sql").write_text(script, encoding="utf-8")
    return folder


def look(path: Path, query: str) -> list[tuple]:
    """What the file really holds, read without Scout's code."""
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(query).fetchall()


def value(connection: sqlite3.Connection) -> int:
    return connection.execute("SELECT n FROM counter").fetchone()["n"]


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "scout.db"


@pytest.fixture
def steps(tmp_path: Path) -> Path:
    return tmp_path / "steps"


@pytest.fixture
def database(path: Path, steps: Path) -> Database:
    """A counter at zero."""
    upgrade(path, migrations(steps, COUNTER))
    return Database(path)


# --- Upgrading ------------------------------------------------------------------


def test_a_new_database_gets_every_migration(path, tmp_path):
    upgrade(path)
    assert look(path, "PRAGMA user_version") == [(len(list(MIGRATIONS.glob("*.sql"))),)]
    assert look(path, "SELECT count(*) FROM listings") == [(0,)]
    assert [file.name for file in tmp_path.iterdir()] == ["scout.db"], "nothing to copy yet"


def test_a_database_is_empty_until_it_is_complete(path, tmp_path):
    assert is_empty(path)
    assert not path.exists(), "looking creates nothing"
    path.touch()
    assert is_empty(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as creating:
        creating.execute("PRAGMA journal_mode = WAL")
        creating.execute("BEGIN IMMEDIATE")
        creating.execute("PRAGMA user_version = 1")
        assert is_empty(path), "not saved yet"
        creating.execute("COMMIT")
        assert not is_empty(path)


def test_a_damaged_database_is_not_an_empty_one(path):
    path.write_bytes(b"anything but a database" * 100)
    with pytest.raises(StoreError, match="abîmées"):
        is_empty(path)


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="nothing is closed")
def test_a_database_out_of_reach_is_not_an_empty_one(path, tmp_path):
    upgrade(path)
    tmp_path.chmod(0)
    try:
        with pytest.raises(StoreError, match="n'a pas accès"):
            is_empty(path)
    finally:
        tmp_path.chmod(0o700)


def test_new_migrations_follow_a_copy_of_the_data(database, path, steps):
    copy = path.with_name("scout.v0001.db")
    copy.write_bytes(b"cut short by a power cut")
    with database.read():  # somebody is reading: what follows is not in the main file yet
        with database.write() as connection:
            connection.execute("UPDATE counter SET n = 7")
        rename = "ALTER TABLE counter RENAME COLUMN n TO total;"
        upgrade(path, migrations(steps, COUNTER, rename, "UPDATE counter SET total = total + 1;"))
    assert look(path, "SELECT total FROM counter") == [(8,)]
    assert look(path, "PRAGMA user_version") == [(3,)]
    assert look(copy, "SELECT n FROM counter") == [(7,)]
    assert look(copy, "PRAGMA user_version") == [(1,)]


def test_the_choices_and_the_notes_of_before_are_still_there(path, tmp_path):
    """What the user had sorted before there were hearts, and the steps that came with them."""
    before = tmp_path / "before"
    before.mkdir()
    for file in MIGRATIONS.glob("000[1-7]_*.sql"):
        shutil.copy(file, before)
    upgrade(path, before)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("INSERT INTO properties (id, created_at) VALUES (1, ''), (2, '')")
        connection.executemany(
            "INSERT INTO decisions VALUES (?, ?, ?, ?, '2026-12-23T09:00:00Z')",
            [(1, "visit_planned", None, "Mardi, 18 h."), (2, "discarded", "price", "")],
        )
        connection.commit()
    upgrade(path)
    planned = Decision(choice=Choice.VISIT_PLANNED, decided_at=START, note="Mardi, 18 h.")
    refused = Decision(choice=Choice.DISCARDED, decided_at=START, reason=Refusal.PRICE)
    with Database(path).read() as connection:
        assert [read_decision(connection, home) for home in (1, 2)] == [planned, refused]


def test_a_home_hidden_because_its_page_led_elsewhere_gets_another_look(path, tmp_path):
    """Not one whose page said that it was sold. And only if its site still lists it."""
    before = tmp_path / "before"
    before.mkdir()
    for file in MIGRATIONS.glob("*.sql"):
        if file.name < "0012":
            shutil.copy(file, before)
    upgrade(path, before)
    closed = "2026-12-23T17:02:32Z"
    answers = {  # what came of its address, then of the one that it led to
        "moved": [("moved", 200), ("moved", 308), ("elsewhere", 200)],
        "sold": [("sold", 308), ("sold", 200)],
        "renamed": [("renamed", 301), ("villa-renamed", 200)],  # its own page, which said « sold »
        "last": [("last", 302)],
        "missing": [("missing", 410)],
        "gone": [("gone", 404)],
    }
    with closing(sqlite3.connect(path)) as connection:
        for name, requests in answers.items():
            url = f"https://exemple.example/{name}"
            home = connection.execute("INSERT INTO properties (created_at) VALUES ('')").lastrowid
            connection.execute(
                "INSERT INTO listings (property_id, source, external_id, channel, url,"
                " first_seen_at, last_seen_at, withdrawn_at, closed_at, title, description,"
                " starting_stock) VALUES (?, 'exemple', ?, 'site', ?, ?, ?, ?, ?, '', '', 1)",
                (home, name, url, closed, closed, closed, closed),
            )
            connection.executemany(
                "INSERT INTO requests (site, purpose, url, sent_at, status)"
                " VALUES ('exemple', 'page', ?, ?, ?)",
                [(f"https://exemple.example/{to}", closed, status) for to, status in requests],
            )
        connection.commit()
    listings = Store.open(path).listings
    known = {name: one.id for name, one in listings.known("exemple").items()}
    assert not any(one.online for one in listings.known("exemple").values()), "not by itself"
    now = datetime(2026, 12, 30, tzinfo=UTC)
    listings.still_online([one for name, one in known.items() if name != "gone"], now)
    online = {name for name, one in listings.known("exemple").items() if one.online}
    assert online == {"moved", "last", "missing"}
    listings.lost(known["moved"], now)
    listings.still_online([known["moved"]], now + timedelta(days=29))
    assert not listings.known("exemple")["moved"].online, "the second time, it is believed"


@pytest.mark.parametrize("end", ["", ";", "; -- the end;", ";\n-- the end\n"])
def test_a_migration_may_hold_any_sql(path, steps, end):
    script = """
        -- a comment; with a semicolon
        CREATE TABLE notes (note TEXT NOT NULL) STRICT; /* another;
        one; */
        CREATE TRIGGER follow AFTER UPDATE ON counter BEGIN
            INSERT INTO notes VALUES ('one;
two');
            INSERT INTO notes VALUES ('it''s three;');
        END;
        UPDATE counter SET n = 1"""
    upgrade(path, migrations(steps, COUNTER, script + end))
    assert look(path, "SELECT note FROM notes") == [("one;\ntwo",), ("it's three;",)]


def test_a_wrong_migration_changes_nothing(database, path, steps):
    good = "CREATE TABLE good (n INTEGER) STRICT;"
    wrong = """
        CREATE TABLE extra (n INTEGER) STRICT;
        UPDATE counter SET n = 99;
        INSERT INTO nowhere VALUES (1);
        DROP TABLE counter;
    """
    with pytest.raises(StoreError) as problem:
        upgrade(path, migrations(steps, COUNTER, good, wrong))
    assert str(problem.value).startswith("Scout n'a pas pu utiliser ses données")
    assert "nowhere" in str(problem.value.__cause__)
    assert look(path, "PRAGMA user_version") == [(1,)]
    assert look(path, "SELECT name FROM sqlite_schema") == [("counter",)]
    assert look(path, "SELECT n FROM counter") == [(0,)]

    upgrade(path, migrations(steps, COUNTER, good, "UPDATE counter SET n = 2;"))
    assert look(path, "PRAGMA user_version") == [(3,)]
    assert look(path, "SELECT n FROM counter") == [(2,)]


def test_rebuilding_a_table_keeps_the_rows_that_point_to_it(path, steps):
    rebuild = """
        CREATE TABLE new_parents (id INTEGER PRIMARY KEY, name TEXT) STRICT;
        INSERT INTO new_parents (id) SELECT id FROM parents;
        DROP TABLE parents;
        ALTER TABLE new_parents RENAME TO parents;
    """
    upgrade(path, migrations(steps, FAMILY, rebuild))
    assert look(path, "SELECT parent_id FROM children") == [(1,)]


def test_a_migration_that_breaks_a_link_is_refused(path, steps):
    with pytest.raises(StoreError):
        upgrade(path, migrations(steps, FAMILY, "DELETE FROM parents;"))
    assert look(path, "SELECT name FROM sqlite_schema") == []


def test_opening_an_up_to_date_database_never_waits(database, path, steps, monkeypatch):
    monkeypatch.setattr("scout.store.database.WRITE_WAIT_SECONDS", 0)
    with database.write() as connection:
        connection.execute("UPDATE counter SET n = 1")
        upgrade(path, steps)
    assert look(path, "SELECT n FROM counter") == [(1,)]
    assert not path.with_name("scout.v0001.db").exists()


def test_a_database_from_a_newer_scout_is_left_alone(path, steps, tmp_path):
    upgrade(path, migrations(steps, COUNTER, "UPDATE counter SET n = 2;"))
    with pytest.raises(StoreError, match="version plus récente"):
        upgrade(path, migrations(tmp_path / "older", COUNTER))
    assert look(path, "PRAGMA user_version") == [(2,)]
    assert look(path, "SELECT n FROM counter") == [(2,)]


@pytest.mark.parametrize(
    "damage",
    [
        lambda content: b"not a database",
        lambda content: content[:50],
        lambda content: content[: len(content) // 2],
    ],
    ids=["something else", "nearly empty", "cut in half"],
)
def test_a_damaged_database_is_explained_and_kept(database, path, steps, damage):
    path.write_bytes(damage(path.read_bytes()))
    damaged = path.read_bytes()
    with pytest.raises(StoreError, match="abîmées"):
        upgrade(path, steps)
    with pytest.raises(StoreError, match="abîmées"), database.read() as connection:
        value(connection)
    assert path.read_bytes() == damaged


def test_damage_deeper_in_the_file_is_explained_when_met(database, path):
    content = path.read_bytes()
    path.write_bytes(content[:4096] + b"\xff" * (len(content) - 4096))
    with pytest.raises(StoreError, match="abîmées"), database.read() as connection:
        value(connection)


@pytest.mark.parametrize("folder", ["missing", "file.txt"])
def test_an_unusable_folder_is_explained(tmp_path, folder):
    (tmp_path / "file.txt").touch()
    with pytest.raises(StoreError) as problem:
        upgrade(tmp_path / folder / "scout.db")
    assert f"« {tmp_path / folder} »" in str(problem.value)


@pytest.mark.skipif(
    os.name == "nt" or os.geteuid() == 0, reason="needs a folder that refuses its own user"
)
def test_a_protected_folder_is_explained(database, path, steps, tmp_path):
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(StoreError, match="le droit d'y écrire"):
            upgrade(path, steps)
    finally:
        tmp_path.chmod(0o700)


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such rights")
def test_only_the_user_can_read_the_files(database, path, steps, tmp_path):
    path.chmod(0o644)  # as after a copy made by hand
    upgrade(path, migrations(steps, COUNTER, "CREATE TABLE more (n INTEGER) STRICT;"))
    with database.write() as connection:
        connection.execute("UPDATE counter SET n = 1")
        rights = {file.name: file.stat().st_mode & 0o777 for file in tmp_path.glob("scout.*")}
    assert rights == dict.fromkeys(
        ["scout.db", "scout.db-wal", "scout.db-shm", "scout.v0001.db"], 0o600
    )


def test_neither_the_name_of_the_folder_nor_a_relative_path_matters(tmp_path, monkeypatch):
    folder = tmp_path / "Zoé & Cie #1, 100% à l'étage"
    folder.mkdir()
    upgrade(folder / "scout.db", migrations(tmp_path / "steps", COUNTER))
    monkeypatch.chdir(folder)
    with Database(Path("scout.db")).write() as connection:
        connection.execute("UPDATE counter SET n = 1")
    assert look(folder / "scout.db", "SELECT n FROM counter") == [(1,)]
    assert [file.name for file in folder.iterdir()] == ["scout.db"], "a connection is still open"


# --- Reading and writing --------------------------------------------------------


@pytest.mark.parametrize("error", [ValueError("mine"), OSError("mine"), KeyboardInterrupt()])
def test_an_exception_undoes_the_write_and_comes_out_unchanged(database, error):
    with pytest.raises(type(error)) as raised, database.write() as connection:
        connection.execute("UPDATE counter SET n = 1")
        raise error
    assert raised.value is error
    with database.read() as connection:
        assert value(connection) == 0


def test_a_sqlite_error_becomes_a_sentence_with_its_cause(database):
    with pytest.raises(StoreError) as problem, database.write() as connection:
        connection.execute("UPDATE counter SET n = 1")
        connection.execute("SELECT * FROM nowhere")
    assert isinstance(problem.value.__cause__, sqlite3.OperationalError)
    assert "nowhere" not in str(problem.value)
    with database.read() as connection:
        assert value(connection) == 0


def test_a_failed_write_frees_the_file_at_once(database, monkeypatch):
    monkeypatch.setattr("scout.store.database.WRITE_WAIT_SECONDS", 0)
    kept = []  # an unfinished query, as the traceback of an error keeps them
    with pytest.raises(ValueError), database.write() as connection:
        kept.append(connection.execute("SELECT 1 UNION SELECT 2"))
        raise ValueError
    with database.write() as connection:
        connection.execute("UPDATE counter SET n = 1")


def test_links_between_tables_are_enforced(path, steps):
    upgrade(path, migrations(steps, FAMILY))
    with pytest.raises(StoreError), Database(path).write() as connection:
        connection.execute("INSERT INTO children VALUES (42)")


def test_a_reader_can_not_write(database):
    with pytest.raises(StoreError), database.read() as connection:
        connection.execute("UPDATE counter SET n = 1")


def test_a_reader_keeps_one_view_while_somebody_writes(database):
    with database.read() as reader:
        with database.write() as writer:
            writer.execute("UPDATE counter SET n = 1")
            with database.read() as other:
                assert value(other) == 0, "not saved yet"
        assert value(reader) == 0, "saved after this view began"
    with database.read() as reader:
        assert value(reader) == 1


def test_a_missing_database_is_not_replaced_by_an_empty_one(path):
    with pytest.raises(StoreError), Database(path).read():
        pass
    with pytest.raises(StoreError), Database(path).write():
        pass
    assert not path.exists()


def test_a_full_disk_is_told_apart_from_a_closed_folder(path, monkeypatch):
    with pytest.raises(StoreError, match="n'a pas accès"), Database(path).read():
        pass
    monkeypatch.setattr(shutil, "disk_usage", lambda folder: SimpleNamespace(free=4096))
    with pytest.raises(StoreError, match="Le disque est plein"), Database(path).read():
        pass


def test_a_new_database_that_stays_busy_is_explained(path, steps, monkeypatch):
    monkeypatch.setattr("scout.store.database.WRITE_WAIT_SECONDS", 0.05)
    path.touch()
    with closing(sqlite3.connect(path, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        with pytest.raises(StoreError, match="Un autre programme"):
            upgrade(path, migrations(steps, COUNTER))
    upgrade(path, steps)
    assert look(path, "SELECT n FROM counter") == [(0,)]


def test_a_busy_database_is_explained(database, monkeypatch):
    monkeypatch.setattr("scout.store.database.WRITE_WAIT_SECONDS", 0.05)
    with (
        database.write(),
        pytest.raises(StoreError, match="Un autre programme"),
        database.write(),
    ):
        pass


def test_a_full_disk_is_explained(database):
    with pytest.raises(StoreError, match="disque est plein"), database.write() as connection:
        connection.execute("PRAGMA max_page_count = 1")  # no room for one more page
        connection.execute("CREATE TABLE large AS SELECT zeroblob(100000)")
    with database.write() as connection:
        connection.execute("UPDATE counter SET n = 1")


# --- Several processes ----------------------------------------------------------

PROCESS = """
import os, sys, time
from pathlib import Path
from scout.store.database import Database, upgrade
print("ready", flush=True)
start = float(sys.stdin.read())
"""


def run(count: int, script: str, *arguments: object) -> list[int]:
    """Exit codes of real processes that start their work at the same moment."""
    command = [sys.executable, "-c", PROCESS + script, *map(str, arguments)]
    pipe = subprocess.PIPE
    started = [subprocess.Popen(command, cwd=ROOT, stdin=pipe, stdout=pipe) for _ in range(count)]
    for process in started:
        process.stdout.readline()  # slow part over: Python and its imports
    start = time.time() + 0.05
    for process in started:
        process.stdin.write(b"%f" % start)
        process.stdin.close()
    codes = [process.wait(timeout=30) for process in started]
    for process in started:
        process.stdout.close()
    return codes


def test_two_processes_write_at_once_and_lose_nothing(database, path):
    add = """
for _ in range(200):
    with Database(Path(sys.argv[1])).write() as connection:
        (n,) = connection.execute("SELECT n FROM counter").fetchone()
        connection.execute("UPDATE counter SET n = ?", (n + 1,))
"""
    assert run(2, add, path) == [0, 0]
    assert look(path, "SELECT n FROM counter") == [(400,)]


@pytest.mark.parametrize("version", [0, 1], ids=["new", "older"])
def test_two_processes_open_the_same_database_together(tmp_path, steps, version):
    folder = tmp_path / "data"
    folder.mkdir()
    paths = [folder / f"{number}.db" for number in range(40)]
    migrations(steps, COUNTER)
    if version == 1:
        for path in paths:
            upgrade(path, steps)
    migrations(steps, COUNTER, "INSERT INTO counter VALUES (1);")
    open_all = """
for number in range(40):
    while time.time() < start + number * 0.005:
        pass  # both processes go at the same moment, every time
    upgrade(Path(sys.argv[1]) / f"{number}.db", Path(sys.argv[2]))
"""
    assert run(2, open_all, folder, steps) == [0, 0]
    for path in paths:
        assert look(path, "PRAGMA user_version") == [(2,)]
        assert look(path, "SELECT n FROM counter") == [(0,), (1,)]
    copies = list(folder.glob("*.v0001.db"))
    assert len(copies) == version * len(paths)
    assert all(look(copy, "SELECT n FROM counter") == [(0,)] for copy in copies)


def test_a_process_killed_while_writing_leaves_nothing(database, path):
    die = """
with Database(Path(sys.argv[1])).write() as connection:
    connection.execute("UPDATE counter SET n = 99")
    os._exit(9)
"""
    assert run(1, die, path) == [9]
    with database.write() as connection:
        assert value(connection) == 0


def of_an_earlier_scout(path: Path, folder: Path, milestone: int) -> Path:
    """Data without anything that came after this milestone: there is one migration in each."""
    folder.mkdir()
    for step in sorted(MIGRATIONS.glob("*.sql"))[:milestone]:
        shutil.copy(step, folder)
    upgrade(path, folder)
    return path


def save_a_listing(connection: sqlite3.Connection, number: int) -> None:
    """In the words of the very first Scout."""
    now = "2026-12-23T09:00:00Z"
    connection.execute("INSERT INTO properties (id, created_at) VALUES (?, ?)", (number, now))
    connection.execute(
        "INSERT INTO listings (id, property_id, source, external_id, channel, title, description,"
        " first_seen_at, last_seen_at, starting_stock)"
        " VALUES (?1, ?1, 'exemple', ?2, 'site', 'Maison inventée', '', ?3, ?3, 1)",
        (number, f"A{number}", now),
    )
    connection.execute("INSERT INTO prices VALUES (?1, ?1, 350000, ?2)", (number, now))


@pytest.fixture
def outdated(path, tmp_path) -> Path:
    return of_an_earlier_scout(path, tmp_path / "first", 1)


def test_whoever_only_looks_is_told_that_the_data_is_outdated(outdated):
    with pytest.raises(StoreError, match="relancez-le : scout stop, puis scout start"):
        Store.existing(outdated)
    Store.open(outdated)
    assert Store.existing(outdated).searches.all() == []


def test_data_never_changes_under_an_earlier_scout_that_still_runs(outdated):
    with pytest.raises(StoreError, match="sa version précédente tourne encore"):
        Store.open(outdated, loop_is_running=True)
    assert is_outdated(outdated)
    Store.open(outdated)
    assert Store.open(outdated, loop_is_running=True).searches.all() == []


def test_a_loop_that_has_just_created_its_data_prevents_nothing(path):
    assert Store.open(path, loop_is_running=True).searches.all() == []


def test_what_the_first_scout_saved_is_still_there(outdated):
    """The real upgrade, on real rows: what was read before is read the same after."""
    with Database(outdated).write() as connection:
        save_a_listing(connection, 1)
    listing = Store.open(outdated).listings.get(1)
    assert (listing.title, listing.photos) == ("Maison inventée", ())
    assert [point.price for point in listing.prices] == [350_000]


def test_a_home_known_before_they_could_be_put_together_keeps_its_address(path, tmp_path):
    """The one that the user has kept in their browser."""
    with Database(of_an_earlier_scout(path, tmp_path / "third", 3)).write() as connection:
        for number in (1, 2):
            save_a_listing(connection, number)
    store = Store.open(path)
    one, other = store.listings.get(1), store.listings.get(2)
    assert store.homes.settle(one, other, Comparison(Likeness.SAME), Judge.RULES, START) == {1}
    assert store.board.estate(2).id == 1
