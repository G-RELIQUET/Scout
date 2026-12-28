-- Milestone 4: what Claude reads in the descriptions, and what it makes of the free wishes.

-- One row per listing and per wish it was held against. Two searches may share a wish.
CREATE TABLE opinions (
    listing_id  INTEGER NOT NULL REFERENCES listings (id) ON DELETE CASCADE,
    wish        TEXT NOT NULL,  -- in the user's own words
    finding     TEXT NOT NULL,
    quote       TEXT,
    formed_at   TEXT NOT NULL,
    PRIMARY KEY (listing_id, wish),
    CHECK (finding = 'unknown' OR quote IS NOT NULL)
) STRICT, WITHOUT ROWID;

-- The score now comes from the rules, like the outcome. This date is the one of Claude's sentence.
ALTER TABLE matches RENAME COLUMN scored_at TO weighed_at;

-- The free wishes on which Claude has yet to give its opinion.
ALTER TABLE matches ADD COLUMN wishes_left INTEGER NOT NULL DEFAULT 0;

-- Questions in a row that Claude left without an answer. After a few, Scout stops asking.
ALTER TABLE listings ADD COLUMN read_tries INTEGER NOT NULL DEFAULT 0;
ALTER TABLE matches ADD COLUMN weigh_tries INTEGER NOT NULL DEFAULT 0;
