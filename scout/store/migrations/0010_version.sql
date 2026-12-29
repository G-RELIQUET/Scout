-- The last version of Scout that was published. See scout/search/steps/updating.py.

CREATE TABLE updates (
    id       INTEGER PRIMARY KEY CHECK (id = 1),
    version  TEXT,          -- « 1.2.0 ». NULL: none was published
    told_at  TEXT NOT NULL  -- when GitHub said so
) STRICT;
