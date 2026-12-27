-- Milestone 5: the mailbox of the alerts, and what the user sends.

-- A page sent by the extension, or a text pasted by hand, until the loop reads it. A number is
-- never given twice: what Claude answers about one would be taken for the answer about another.
CREATE TABLE captures (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    channel     TEXT NOT NULL,
    url         TEXT,
    title       TEXT NOT NULL DEFAULT '',
    content     TEXT NOT NULL DEFAULT '',  -- without phone numbers nor addresses. Emptied once read
    photos      TEXT NOT NULL DEFAULT '[]',
    status      TEXT NOT NULL DEFAULT 'waiting',
    sent_at     TEXT NOT NULL,
    read_at     TEXT,
    for_claude  INTEGER NOT NULL DEFAULT 0,  -- no rule could read it
    tries       INTEGER NOT NULL DEFAULT 0,
    listing_id  INTEGER REFERENCES listings (id) ON DELETE SET NULL,
    problem     TEXT
) STRICT;

CREATE INDEX captures_waiting ON captures (id) WHERE status = 'waiting';

-- The browsers whose extension may send a page, and do nothing else.
CREATE TABLE browsers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    extension     TEXT NOT NULL UNIQUE,  -- the name that each one takes: paired twice, it is here once
    token         TEXT NOT NULL UNIQUE,  -- its SHA-256: it sends no page, but proves to the
                                         -- extension that Scout is Scout
    paired_at     TEXT NOT NULL,
    last_sent_at  TEXT
) STRICT;

-- The mailbox kept for the alerts. Its password is in the keychain of the computer.
CREATE TABLE mailbox (
    only          INTEGER PRIMARY KEY CHECK (only = 1),
    address       TEXT NOT NULL,
    server        TEXT NOT NULL,
    port          INTEGER NOT NULL,
    folder        TEXT NOT NULL,
    connected_at  TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'new',
    problem       TEXT,
    tried_at      TEXT,
    read_at       TEXT,
    validity      INTEGER,             -- what the server calls this state of the folder
    last_uid      INTEGER NOT NULL DEFAULT 0,  -- all the messages until this one were looked at
    stops         INTEGER NOT NULL DEFAULT 0   -- passes in a row that went no further
) STRICT;

-- The alerts met in it. Neither their words nor their links.
CREATE TABLE alerts (
    validity  INTEGER NOT NULL,
    uid       INTEGER NOT NULL,
    portal    TEXT NOT NULL,  -- empty: the mailbox could not say who wrote it
    sent_at   TEXT NOT NULL,
    found     INTEGER NOT NULL DEFAULT 0,  -- listings that it gave
    unread    INTEGER NOT NULL DEFAULT 0,  -- those that it shows, and that nobody could read
    shown     INTEGER,        -- all those that it shows, adverts included. NULL: it was not opened
    PRIMARY KEY (validity, uid)
) STRICT, WITHOUT ROWID;

-- The listings of an alert that no rule could read, until Claude does.
CREATE TABLE alert_cards (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    validity  INTEGER NOT NULL,
    uid       INTEGER NOT NULL,
    text      TEXT NOT NULL,     -- without phone numbers nor e-mail addresses
    url       TEXT,
    photos    TEXT NOT NULL DEFAULT '[]',
    tries     INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (validity, uid) REFERENCES alerts (validity, uid) ON DELETE CASCADE
) STRICT;

CREATE INDEX alert_cards_of ON alert_cards (validity, uid);

-- A page that the user sends may be one that Scout knows already.
CREATE INDEX listings_url ON listings (url);
