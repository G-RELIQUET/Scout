-- Homes that cost less than before: see scout/core/price_story.py, which finds them.

-- One line for each time that a home was lowered. A price that goes up again and comes back is no
-- news: the line stays, and says so.
CREATE TABLE drops (
    listing_id   INTEGER NOT NULL REFERENCES listings (id) ON DELETE CASCADE,  -- it asks less
    dropped_at   TEXT NOT NULL,
    was_id       INTEGER NOT NULL REFERENCES listings (id) ON DELETE CASCADE,  -- it asked more
    before       INTEGER NOT NULL,
    price        INTEGER NOT NULL CHECK (price > 0 AND price < before),
    cause        TEXT NOT NULL,
    noticed_at   TEXT NOT NULL,  -- by Scout: a home may be recognised days after it came back
    seen_at      TEXT,           -- by the user. NULL: it is news
    holds        INTEGER NOT NULL DEFAULT 1 CHECK (holds IN (0, 1)),  -- it still costs less
    PRIMARY KEY (listing_id, dropped_at)
) STRICT, WITHOUT ROWID;

CREATE INDEX drops_by_the_other ON drops (was_id);
