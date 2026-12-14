-- Day 7: many residents report the same common-area problem (e.g. the Block B garbage room) -> one ticket.
-- A new report that the AI finds is the SAME problem as an open ticket is joined to it ("linked"):
-- the resident gets that ticket's number and every update; staff and the contractor work on one ticket.
-- New databases get this from init.sql. For an existing database, run once:
--   docker compose exec -T db psql -U fixflow -d fixflow < db/migrations/003_day7_same_problem.sql

ALTER TABLE complaints ADD COLUMN IF NOT EXISTS same_as INT REFERENCES complaints(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS complaints_same_as_idx ON complaints (same_as);

ALTER TABLE complaints DROP CONSTRAINT IF EXISTS complaints_status_check;
ALTER TABLE complaints ADD CONSTRAINT complaints_status_check
    CHECK (status IN ('new', 'not_sorted', 'auto_replied', 'open', 'waiting_approval', 'approved',
                      'rejected', 'assigned', 'in_progress', 'done', 'closed', 'linked'));

DO $$
BEGIN
    -- Only a linked report points to a main ticket, and never to itself.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'complaints_same_as_check') THEN
        ALTER TABLE complaints ADD CONSTRAINT complaints_same_as_check
            CHECK (same_as IS NULL OR (same_as <> id AND status IN ('linked', 'closed')));
    END IF;
END $$;
