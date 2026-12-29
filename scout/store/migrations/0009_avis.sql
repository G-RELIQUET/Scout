-- What the user wants to be told on the screen of their computer. See scout/notify.py.

CREATE TABLE notices (
    id       INTEGER PRIMARY KEY CHECK (id = 1),
    enabled  INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    since    TEXT NOT NULL,  -- when it was turned on, or off
    told_at  TEXT            -- the last notice, shown or refused by the computer
) STRICT;

-- The listings that are no news on the screen: told, or there before the user asked to be told.
-- No moment decides of it: the clock of a computer may be wrong for a day.
CREATE TABLE told (
    listing_id INTEGER PRIMARY KEY REFERENCES listings (id) ON DELETE CASCADE
) STRICT;

ALTER TABLE drops ADD COLUMN told INTEGER NOT NULL DEFAULT 0 CHECK (told IN (0, 1));
