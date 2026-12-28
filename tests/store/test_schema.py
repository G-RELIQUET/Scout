"""The SQL itself, without the code that will use it."""

import sqlite3
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).parents[2] / "scout" / "store" / "migrations"
NOW = "2026-12-23T09:15:00Z"


@pytest.fixture
def database():
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    for file in sorted(MIGRATIONS.glob("*.sql")):
        connection.executescript(file.read_text(encoding="utf-8"))
    yield connection
    connection.close()


def add_listing(database: sqlite3.Connection, external_id: str = "1") -> int:
    database.execute("INSERT INTO properties (created_at) VALUES (?)", (NOW,))
    return database.execute(
        "INSERT INTO listings (property_id, source, external_id, channel, title, description,"
        " first_seen_at, last_seen_at, starting_stock)"
        " VALUES (last_insert_rowid(), 'exemple', ?, 'site', '', '', ?, ?, 0)",
        (external_id, NOW, NOW),
    ).lastrowid


def test_files_are_numbered_without_a_gap():
    numbers = [int(file.name[:4]) for file in sorted(MIGRATIONS.glob("*.sql"))]
    assert numbers == list(range(1, len(numbers) + 1))


def test_every_table_checks_its_types(database):
    tables = database.execute("PRAGMA table_list").fetchall()
    ours = {name: strict for _, name, _, _, _, strict in tables if not name.startswith("sqlite_")}
    assert "listings" in ours
    assert all(ours.values()), ours


def test_the_same_listing_is_never_stored_twice(database):
    add_listing(database)
    with pytest.raises(sqlite3.IntegrityError):
        add_listing(database)


def test_a_fact_read_in_a_text_needs_its_quote(database):
    row = "INSERT INTO facts VALUES (?, 'garden', ?, 'true', ?, ?)"
    listing = add_listing(database)
    database.execute(row, (listing, "field", None, NOW))
    with pytest.raises(sqlite3.IntegrityError):
        database.execute(row, (listing, "text", None, NOW))


def test_an_opinion_needs_its_quote_unless_the_listing_says_nothing(database):
    row = "INSERT INTO opinions VALUES (?, 'au calme', ?, ?, ?)"
    listing = add_listing(database)
    database.execute(row, (listing, "unknown", None, NOW))
    database.execute("DELETE FROM opinions")
    for finding in ("met", "not_met"):
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(row, (listing, finding, None, NOW))


def test_the_choice_of_the_user_protects_its_property(database):
    add_listing(database)
    database.execute("INSERT INTO decisions VALUES (1, 'kept', NULL, '', ?, 0)", (NOW,))
    database.execute("DELETE FROM listings")
    with pytest.raises(sqlite3.IntegrityError):
        database.execute("DELETE FROM properties")


def test_there_is_one_state_of_the_loop(database):
    database.execute("INSERT INTO loop_state VALUES (1, '{}')")
    with pytest.raises(sqlite3.IntegrityError):
        database.execute("INSERT INTO loop_state VALUES (2, '{}')")
