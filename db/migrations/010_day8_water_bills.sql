-- Improvement guide item 6 (FR-43): water bills from meter readings. Code calculates the consumption and the charge;
-- staff verify a draft before it is issued; corrections are kept. A property where residents pay the water company
-- directly (water_managed = false) gets no JMB water bills. For a database created before 17 Dec 2026.
-- Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/010_day8_water_bills.sql | docker compose exec -T db psql -U fixflow -d fixflow
ALTER TABLE fee_settings ADD COLUMN IF NOT EXISTS water_managed BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE fee_settings ADD COLUMN IF NOT EXISTS water_tier1_m3 NUMERIC(8, 1) NOT NULL DEFAULT 20;      -- first block
ALTER TABLE fee_settings ADD COLUMN IF NOT EXISTS water_tier1_rate NUMERIC(8, 2) NOT NULL DEFAULT 0.57;  -- RM per m3
ALTER TABLE fee_settings ADD COLUMN IF NOT EXISTS water_tier2_rate NUMERIC(8, 2) NOT NULL DEFAULT 1.03;  -- above it
ALTER TABLE fee_settings ADD COLUMN IF NOT EXISTS water_minimum_rm NUMERIC(8, 2) NOT NULL DEFAULT 6.00;  -- per bill
CREATE TABLE IF NOT EXISTS water_readings (
    id            SERIAL PRIMARY KEY,
    unit_id       INT NOT NULL REFERENCES units(id),
    period        DATE NOT NULL CHECK (EXTRACT(DAY FROM period) = 1),
    previous_m3   NUMERIC(10, 1) NOT NULL CHECK (previous_m3 >= 0),
    current_m3    NUMERIC(10, 1) NOT NULL,
    consumption_m3 NUMERIC(10, 1) NOT NULL CHECK (consumption_m3 >= 0),
    amount_rm     NUMERIC(10, 2) NOT NULL CHECK (amount_rm >= 0),
    flag          VARCHAR(160),                  -- why the reading needs a second look (NULL = looks normal)
    status        VARCHAR(10) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'issued')),
    read_by       INT NOT NULL REFERENCES staff_users(id),
    verified_by   INT REFERENCES staff_users(id),
    issued_at     TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (current_m3 >= previous_m3),
    UNIQUE (unit_id, period)
);
CREATE TABLE IF NOT EXISTS water_reading_changes (
    id           SERIAL PRIMARY KEY,
    reading_id   INT NOT NULL REFERENCES water_readings(id),
    old_current  NUMERIC(10, 1) NOT NULL,
    new_current  NUMERIC(10, 1) NOT NULL,
    reason       VARCHAR(200) NOT NULL,
    changed_by   INT NOT NULL REFERENCES staff_users(id),
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
