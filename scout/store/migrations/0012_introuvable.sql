-- When the page of a listing led nowhere, although its site still had it in its list. It is asked
-- for again the day after, before it is believed. NULL once the page speaks of its home again. The
-- same moment as closed_at: that happened once, and the listing is put away for a day only.
ALTER TABLE listings ADD COLUMN lost_at TEXT;

-- Until now, such a page was believed at once, for a week or for a month. Those that are closed
-- for that reason are asked for once more, if their site still lists them. Not when the address led
-- to another one that has the number of the listing: its own page was read, and it said « sold ».
UPDATE listings
SET lost_at = closed_at
WHERE closed_at IS NOT NULL AND (
    SELECT status IN (404, 410) OR status IN (301, 302, 303, 307, 308) AND NOT coalesce((
        SELECT status = 200 AND instr(url, external_id) FROM requests AS after
        WHERE after.id > page.id AND +after.site = page.site ORDER BY after.id LIMIT 1
    ), 0)
    FROM requests AS page
    WHERE site = listings.source AND url = listings.url ORDER BY id DESC LIMIT 1
);
