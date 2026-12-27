-- Milestone 7: the trips of a search, and what the public services say around a home.

ALTER TABLE searches ADD COLUMN trips TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(trips));

-- 1: a public service. Its line holds its pauses and the user's choice, and it has no listing.
ALTER TABLE sources ADD COLUMN public INTEGER NOT NULL DEFAULT 0 CHECK (public IN (0, 1));

-- One line for each question asked of a public service, with its last answer. All of it can be
-- asked again: a migration that changes the shape of an answer only has to empty this table.
CREATE TABLE public_answers (
    service      TEXT NOT NULL,
    about        TEXT NOT NULL,  -- a town, a place, the way to an address: see scout/core/public.py
    answer       TEXT CHECK (json_valid(answer)),  -- NULL: none so far
    dated        TEXT,           -- the last day that it speaks of. NULL: the day it was given
    answered_at  TEXT,
    tried_at     TEXT NOT NULL,
    problem      TEXT,           -- French: why the last try gave nothing. NULL: it gave this answer
    PRIMARY KEY (service, about)
) STRICT;
