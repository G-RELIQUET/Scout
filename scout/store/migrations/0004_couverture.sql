-- Milestone 6: more sites, local agencies, and the same home on several sites.

-- What the site lets be done with its texts, by the signals of its robots.txt.
ALTER TABLE sources ADD COLUMN texts TEXT NOT NULL DEFAULT 'free';

-- 1: a network that this version of Scout no longer reads. Its listings may still be there, and
-- what it asks about their texts holds.
ALTER TABLE sources ADD COLUMN retired INTEGER NOT NULL DEFAULT 0 CHECK (retired IN (0, 1));

-- The searches made on a site whose addresses say no town: one town and one kind each.
CREATE TABLE town_pages (
    source    TEXT NOT NULL,     -- the key of the site
    name      TEXT NOT NULL,     -- in the words of its source: « maison 44109 »
    wanted    INTEGER NOT NULL CHECK (wanted IN (0, 1)),  -- by the active searches
    tried_at  TEXT,
    read_at   TEXT,              -- the last time that all its results were read
    address   TEXT,              -- of its first page. NULL once read: the site has none
    found     INTEGER NOT NULL DEFAULT 0,  -- how many listings it showed then
    unplaced  INTEGER NOT NULL DEFAULT 0,  -- those whose town was not recognised
    unlisted  TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(unlisted)),  -- external ids of those
                                 -- that the whole list of the site did not hold
    PRIMARY KEY (source, name)
) STRICT, WITHOUT ROWID;

-- The local agencies that Scout knows. Each one is a line of « sources » too: its site, its
-- state, its pauses and the user's choice.
CREATE TABLE agencies (
    source     TEXT PRIMARY KEY REFERENCES sources (key) ON DELETE CASCADE,
    rank       INTEGER,  -- 0 for the nearest to the active searches. NULL: too far for now
    town       TEXT,     -- the name of that of its office nearest to them
    standing   TEXT NOT NULL DEFAULT 'new',
    looked_at  TEXT,
    visited_at TEXT,     -- the end of its last visit, whatever came of it. NULL: to be visited
    reader     TEXT,     -- with standing 'read': who reads it, and where its listings are
    clues      TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(clues)),
    notice     TEXT,     -- the address of its legal notice
    clause     TEXT      -- with standing 'conditions': the sentence that closes it
) STRICT, WITHOUT ROWID;

-- What the user turns on or off as a whole. No line: on.
CREATE TABLE switches (
    name     TEXT PRIMARY KEY,
    enabled  INTEGER NOT NULL CHECK (enabled IN (0, 1))
) STRICT, WITHOUT ROWID;

-- A home on sale with several agencies: its listings share one property. The others are left
-- empty, and each remembers the listing that it was made for, so that an old link still leads
-- to the right home, and that a listing taken back out of a group finds its property again.
ALTER TABLE properties ADD COLUMN listing_id INTEGER REFERENCES listings (id) ON DELETE SET NULL;
UPDATE properties SET listing_id = (SELECT min(id) FROM listings WHERE property_id = properties.id);
CREATE INDEX properties_by_listing ON properties (listing_id);

-- The last time that a listing was held against the others. NULL: not since it last changed.
ALTER TABLE listings ADD COLUMN compared_at TEXT;

-- When its site last gave no answer for its page. NULL: it has shown it since.
ALTER TABLE listings ADD COLUMN silent_at TEXT;

-- Every town that a listing may be in, as it was then: only those of one town are compared.
CREATE TABLE listing_towns (
    listing_id  INTEGER NOT NULL REFERENCES listings (id) ON DELETE CASCADE,
    insee       TEXT NOT NULL,
    PRIMARY KEY (listing_id, insee)
) STRICT, WITHOUT ROWID;

CREATE INDEX listing_towns_by_code ON listing_towns (insee);

-- Those of two towns next to each other, when they have the same plot.
CREATE INDEX facts_by_plot ON facts (CAST(value AS REAL)) WHERE name = 'land_area';

-- Two listings held side by side, for those that look alike.
CREATE TABLE pairs (
    one         INTEGER NOT NULL REFERENCES listings (id) ON DELETE CASCADE,
    other       INTEGER NOT NULL REFERENCES listings (id) ON DELETE CASCADE,
    likeness    TEXT NOT NULL,
    judge       TEXT NOT NULL,  -- what the user says is never questioned
    reasons     TEXT NOT NULL CHECK (json_valid(reasons)),
    odds        REAL NOT NULL,  -- by rules: how likely it is that both are one home
    tries       INTEGER NOT NULL DEFAULT 0,  -- how many times Claude was asked in vain
    judged_at   TEXT NOT NULL,
    PRIMARY KEY (one, other),
    CHECK (one < other)
) STRICT, WITHOUT ROWID;

CREATE INDEX pairs_by_other ON pairs (other);
