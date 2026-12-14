-- Day 7: staff can log a complaint that came by phone, at the counter or from the guardhouse
-- (for when a resident cannot use Telegram: no signal, no internet, or the bot is down).
-- New databases get this from init.sql. For an existing database, run once:
--   docker compose exec -T db psql -U fixflow -d fixflow < db/migrations/002_day7_staff_logged.sql

ALTER TABLE complaints ALTER COLUMN resident_id DROP NOT NULL;
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS unit_id INT REFERENCES units(id);
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS source VARCHAR(20) NOT NULL DEFAULT 'telegram';
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS logged_by INT REFERENCES staff_users(id);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'complaints_source_check') THEN
        ALTER TABLE complaints ADD CONSTRAINT complaints_source_check
            CHECK (source IN ('telegram', 'phone', 'walk_in', 'guardhouse'));
    END IF;
    -- Every ticket comes from a Telegram resident or was logged by a staff member.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'complaints_who_check') THEN
        ALTER TABLE complaints ADD CONSTRAINT complaints_who_check
            CHECK ((source = 'telegram' AND resident_id IS NOT NULL)
                OR (source <> 'telegram' AND resident_id IS NULL AND logged_by IS NOT NULL));
    END IF;
END $$;
