-- Times are UTC text to the second, "2026-12-23T09:15:00Z": they sort as text.
-- Lists of allowed choices live in Python enums, not here: SQLite can only change
-- a CHECK by rebuilding the table.

CREATE TABLE searches (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    active      INTEGER NOT NULL CHECK (active IN (0, 1)),
    criteria    TEXT NOT NULL CHECK (json_valid(criteria)),
    wishes      TEXT NOT NULL CHECK (json_valid(wishes)),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
) STRICT;

-- One home, whatever the number of sites that advertise it.
CREATE TABLE properties (
    id          INTEGER PRIMARY KEY,
    created_at  TEXT NOT NULL
) STRICT;

-- One row per listing and per site. It gets its own property at once.
CREATE TABLE listings (
    id              INTEGER PRIMARY KEY,
    property_id     INTEGER NOT NULL REFERENCES properties (id),
    source          TEXT NOT NULL,
    external_id     TEXT NOT NULL,
    channel         TEXT NOT NULL,
    url             TEXT,
    title           TEXT NOT NULL,
    description     TEXT NOT NULL,
    published_at    TEXT,
    first_seen_at   TEXT NOT NULL,
    last_seen_at    TEXT NOT NULL,
    opened_at       TEXT,
    read_at         TEXT,
    withdrawn_at    TEXT,
    starting_stock  INTEGER NOT NULL CHECK (starting_stock IN (0, 1)),
    UNIQUE (source, external_id)
) STRICT;

CREATE INDEX listings_by_property ON listings (property_id);

-- A new row only when the price changes.
CREATE TABLE prices (
    id          INTEGER PRIMARY KEY,
    listing_id  INTEGER NOT NULL REFERENCES listings (id) ON DELETE CASCADE,
    price       INTEGER NOT NULL CHECK (price > 0),
    seen_at     TEXT NOT NULL
) STRICT;

CREATE INDEX prices_by_listing ON prices (listing_id, id);

-- Two origins may disagree on the same fact: both are kept.
CREATE TABLE facts (
    listing_id  INTEGER NOT NULL REFERENCES listings (id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    origin      TEXT NOT NULL,
    value       TEXT NOT NULL CHECK (json_valid(value)),
    quote       TEXT,
    seen_at     TEXT NOT NULL,
    PRIMARY KEY (listing_id, name, origin),
    CHECK (origin <> 'text' OR quote IS NOT NULL)
) STRICT, WITHOUT ROWID;

CREATE TABLE matches (
    search_id    INTEGER NOT NULL REFERENCES searches (id) ON DELETE CASCADE,
    property_id  INTEGER NOT NULL REFERENCES properties (id) ON DELETE CASCADE,
    outcome      TEXT NOT NULL,
    judgments    TEXT NOT NULL CHECK (json_valid(judgments)),
    judged_at    TEXT NOT NULL,
    score        REAL CHECK (score BETWEEN 0 AND 100),
    summary      TEXT,
    scored_at    TEXT,
    PRIMARY KEY (search_id, property_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX matches_by_property ON matches (property_id);

-- The user's own choice. Nothing the loop does may change or delete it.
CREATE TABLE decisions (
    property_id  INTEGER PRIMARY KEY REFERENCES properties (id),
    choice       TEXT NOT NULL,
    reason       TEXT,
    note         TEXT NOT NULL,
    decided_at   TEXT NOT NULL
) STRICT;

-- What the dashboard asks of the loop.
CREATE TABLE controls (
    id           INTEGER PRIMARY KEY,
    kind         TEXT NOT NULL,
    payload      TEXT NOT NULL CHECK (json_valid(payload)),
    asked_at     TEXT NOT NULL,
    answered_at  TEXT,
    answer       TEXT
) STRICT;

CREATE INDEX controls_waiting ON controls (id) WHERE answered_at IS NULL;

-- One row: the last sign of life of the loop.
CREATE TABLE loop_state (
    id        INTEGER PRIMARY KEY CHECK (id = 1),
    snapshot  TEXT NOT NULL CHECK (json_valid(snapshot))
) STRICT;

CREATE TABLE runs (
    id           INTEGER PRIMARY KEY,
    task         TEXT NOT NULL,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    outcome      TEXT,
    report       TEXT NOT NULL CHECK (json_valid(report))
) STRICT;

CREATE INDEX runs_by_task ON runs (task, id);

CREATE TABLE brain_calls (
    id             INTEGER PRIMARY KEY,
    called_at      TEXT NOT NULL,
    task           TEXT NOT NULL,
    model          TEXT NOT NULL,
    input_tokens   INTEGER,  -- NULL when Claude said nothing of it
    output_tokens  INTEGER,
    duration_ms    INTEGER NOT NULL,
    succeeded      INTEGER NOT NULL CHECK (succeeded IN (0, 1))
) STRICT;

CREATE INDEX brain_calls_by_time ON brain_calls (called_at);
