-- Day 10 (FR-49): more for residents in Telegram – /fees (their balance), /announcements (from the JMB), /contact
-- (each property's office and guardhouse; emergencies give that property's guardhouse number).
-- For a database that already has migration 015. Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/016_day10_resident_extras.sql | docker compose exec -T db psql -U fixflow -d fixflow
ALTER TABLE properties ADD COLUMN IF NOT EXISTS guardhouse_phone VARCHAR(30);
ALTER TABLE properties ADD COLUMN IF NOT EXISTS office_phone VARCHAR(30);
ALTER TABLE properties ADD COLUMN IF NOT EXISTS office_email VARCHAR(255);
ALTER TABLE properties ADD COLUMN IF NOT EXISTS office_hours VARCHAR(120);
-- Mock numbers for the demo properties (change them on the Properties page).
UPDATE properties SET guardhouse_phone = COALESCE(guardhouse_phone, '03-0000 0000'),
                      office_phone = COALESCE(office_phone, '03-0000 0001'),
                      office_hours = COALESCE(office_hours, 'Mon-Fri 9 am - 5 pm, Sat 9 am - 1 pm');

CREATE TABLE IF NOT EXISTS announcements (
    id           SERIAL PRIMARY KEY,
    property_id  INT NOT NULL REFERENCES properties(id),
    title        VARCHAR(120) NOT NULL,
    body         VARCHAR(2000) NOT NULL,
    created_by   INT REFERENCES staff_users(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_count   INT NOT NULL DEFAULT 0,     -- residents who got it on Telegram
    failed_count INT NOT NULL DEFAULT 0      -- blocked the bot, etc.
);
CREATE INDEX IF NOT EXISTS announcements_property_idx ON announcements (property_id, created_at DESC);
