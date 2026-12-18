-- Day 10 (FR-47): residents are added by the office with name, email, phone and unit; they confirm by an email link;
-- in Telegram they share their phone number (Telegram's own button, so it is really their number) and the bot links
-- them to their unit and property. Moving out frees the Telegram account and keeps the history.
-- For a database that already has migration 013. Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/014_day10_resident_profiles.sql | docker compose exec -T db psql -U fixflow -d fixflow
CREATE TABLE IF NOT EXISTS resident_profiles (
    id                SERIAL PRIMARY KEY,
    unit_id           INT NOT NULL REFERENCES units(id),
    full_name         VARCHAR(100) NOT NULL,
    email             VARCHAR(255) NOT NULL,
    phone             VARCHAR(16) NOT NULL CHECK (phone ~ '^[0-9]{9,15}$'),  -- digits with country code: 60123456789
    occupant          VARCHAR(10) NOT NULL DEFAULT 'owner' CHECK (occupant IN ('owner', 'tenant')),
    token_hash        CHAR(64) UNIQUE,                 -- SHA-256 of the email link token (never the token)
    token_expires_at  TIMESTAMPTZ,
    email_verified_at TIMESTAMPTZ,
    resident_id       INT UNIQUE REFERENCES residents(id) ON DELETE SET NULL,  -- set when Telegram is linked
    created_by        INT REFERENCES staff_users(id) ON DELETE SET NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    moved_out_at      TIMESTAMPTZ
);
-- One person per phone number while they live here (the bot finds them by it).
CREATE UNIQUE INDEX IF NOT EXISTS resident_profiles_phone_active ON resident_profiles (phone) WHERE moved_out_at IS NULL;
CREATE INDEX IF NOT EXISTS resident_profiles_unit_idx ON resident_profiles (unit_id);
-- Moved out: the Telegram link is removed (ids replaced by the negative row id), so the bot no longer knows them and
-- the same Telegram account can register again elsewhere; their tickets stay with the unit.
ALTER TABLE residents ADD COLUMN IF NOT EXISTS left_at TIMESTAMPTZ;
