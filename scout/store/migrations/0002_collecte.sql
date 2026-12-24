-- Milestone 2: the sites that the loop surveys, and every request it sends them.

-- Photos stay on their site: only their addresses are kept (decision D15).
ALTER TABLE listings ADD COLUMN photos TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(photos));

-- When its own page said that it is sold or gone. The list of the site may name it for weeks more.
ALTER TABLE listings ADD COLUMN closed_at TEXT;

-- One row per site that this version of Scout can read.
CREATE TABLE sources (
    key           TEXT PRIMARY KEY,
    label         TEXT NOT NULL,
    home          TEXT NOT NULL,
    kinds         TEXT NOT NULL CHECK (json_valid(kinds)),
    enabled       INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),  -- the user's choice
    status        TEXT NOT NULL,
    problem       TEXT,
    paused_until  TEXT,
    refusals      INTEGER NOT NULL DEFAULT 0,  -- in a row
    unreadable    INTEGER NOT NULL DEFAULT 0,  -- pages in a row that Scout could not read
    tried_at      TEXT,
    surveyed_at   TEXT,     -- last complete survey, described by the three columns below
    listed        INTEGER,  -- sale listings in the whole list
    unplaced      INTEGER,  -- those whose town was not recognised
    coverage      TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(coverage))  -- what was asked then
) STRICT, WITHOUT ROWID;

-- One row per request: it gives the pace, the daily limit and the proof of both.
CREATE TABLE requests (
    id        INTEGER PRIMARY KEY,
    site      TEXT NOT NULL,  -- the key of its source
    purpose   TEXT NOT NULL,
    url       TEXT NOT NULL,
    sent_at   TEXT NOT NULL,
    ended_at  TEXT,
    status    INTEGER         -- the HTTP code. NULL: no answer
) STRICT;

CREATE INDEX requests_by_site ON requests (site, sent_at);
