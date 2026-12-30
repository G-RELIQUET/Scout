-- How far Scout may go into the Claude plan of the user, as they set it in « État ».
-- NULL: nothing was chosen there, and scout.yaml decides. The bounds are those of
-- scout/core/settings.py.

CREATE TABLE limits (
    id                     INTEGER PRIMARY KEY CHECK (id = 1),
    five_hour_max_percent  INTEGER CHECK (five_hour_max_percent BETWEEN 10 AND 95),
    weekly_max_percent     INTEGER CHECK (weekly_max_percent BETWEEN 10 AND 95)
) STRICT;
