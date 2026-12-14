-- Day 1: email verification and a unique company name (so the seed script can run more than once).
-- New databases get this from init.sql. For a database created before Day 1, run once:
--   docker compose exec -T db psql -U fixflow -d fixflow < db/migrations/001_day1_login.sql

-- One-time links in the "verify your email" message (FR-20). Only a SHA-256 hash of the link token is stored.
CREATE TABLE IF NOT EXISTS email_verifications (
    id          SERIAL PRIMARY KEY,
    user_id     INT NOT NULL REFERENCES staff_users(id) ON DELETE CASCADE,
    token_hash  CHAR(64) UNIQUE NOT NULL,
    expires_at  TIMESTAMPTZ NOT NULL,
    used_at     TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'contractor_companies_name_key') THEN
        ALTER TABLE contractor_companies ADD CONSTRAINT contractor_companies_name_key UNIQUE (name);
    END IF;
END $$;
