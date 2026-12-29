-- A heart on a home, whatever its step. See scout/core/decision.py.
ALTER TABLE decisions ADD COLUMN loved INTEGER NOT NULL DEFAULT 0 CHECK (loved IN (0, 1));
