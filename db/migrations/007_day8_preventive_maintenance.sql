-- Improvement guide item 8 (FR-39): scheduled preventive maintenance. Each asset (pool, lift, gym ...) has a
-- contractor, a checklist and an interval; every due visit becomes a ticket with a job, so the normal contractor
-- flow (accept -> start -> done -> staff check) is reused. For a database created before 17 Dec 2026.
-- Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/007_day8_preventive_maintenance.sql | docker compose exec -T db psql -U fixflow -d fixflow
CREATE TABLE IF NOT EXISTS assets (
    id             SERIAL PRIMARY KEY,
    name           VARCHAR(120) NOT NULL,        -- what is serviced, e.g. "Swimming pool maintenance"
    location       VARCHAR(120) NOT NULL,        -- where, e.g. "Block A, level 5 pool deck"
    block          VARCHAR(5),
    category       VARCHAR(20) NOT NULL CHECK (category IN ('pool', 'gym', 'lift', 'landscaping', 'cleaning',
                                                            'water_tank', 'electrical', 'other')),
    company_id     INT NOT NULL REFERENCES contractor_companies(id),
    checklist      TEXT NOT NULL,                -- one task per line, sent with every job
    interval_days  INT NOT NULL CHECK (interval_days BETWEEN 1 AND 366),
    next_due       DATE NOT NULL,                -- the next service visit (Malaysia date)
    active         BOOLEAN NOT NULL DEFAULT true,
    created_by     INT NOT NULL REFERENCES staff_users(id),  -- receives the contractor's step emails
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- One row per asset and date: running the scheduler twice never makes a second visit.
CREATE TABLE IF NOT EXISTS maintenance_visits (
    id            SERIAL PRIMARY KEY,
    asset_id      INT NOT NULL REFERENCES assets(id),
    due_date      DATE NOT NULL,
    complaint_id  INT NOT NULL REFERENCES complaints(id),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (asset_id, due_date)
);
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS asset_id INT REFERENCES assets(id);
-- A scheduled visit is a ticket without a resident or a staff logger.
ALTER TABLE complaints DROP CONSTRAINT IF EXISTS complaints_source_check;
ALTER TABLE complaints ADD CONSTRAINT complaints_source_check
    CHECK (source IN ('telegram', 'phone', 'walk_in', 'guardhouse', 'schedule'));
ALTER TABLE complaints DROP CONSTRAINT IF EXISTS complaints_who_check;
ALTER TABLE complaints ADD CONSTRAINT complaints_who_check CHECK ((source = 'telegram' AND resident_id IS NOT NULL)
    OR (source IN ('phone', 'walk_in', 'guardhouse') AND resident_id IS NULL AND logged_by IS NOT NULL)
    OR (source = 'schedule' AND resident_id IS NULL));
