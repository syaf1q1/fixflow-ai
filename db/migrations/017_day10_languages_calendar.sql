-- Day 10 (FR-51, FR-52): Mandarin and Tamil with an English translation for staff; voice and video complaints;
-- bookings added to Google Calendar and emailed through Composio.
-- For a database that already has migration 016. Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/017_day10_languages_calendar.sql | docker compose exec -T db psql -U fixflow -d fixflow
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS language VARCHAR(5);      -- zh or ta (NULL = Malay or English)
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS text_en TEXT;             -- English translation for staff
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS input_kind VARCHAR(10) NOT NULL DEFAULT 'text';  -- text, voice, video
ALTER TABLE residents ADD COLUMN IF NOT EXISTS language VARCHAR(5);       -- the language of their last message

ALTER TABLE bookings ADD COLUMN IF NOT EXISTS request_text TEXT;          -- the resident's own words (AI assistant)
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS request_text_en TEXT;       -- English translation for staff
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS request_language VARCHAR(5);
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS calendar_event_id VARCHAR(255);
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS calendar_status VARCHAR(10) NOT NULL DEFAULT 'none';
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS emailed_at TIMESTAMPTZ;     -- confirmation email sent
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS sync_error VARCHAR(300);
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS sync_attempts INT NOT NULL DEFAULT 0;
DO $$ BEGIN
    ALTER TABLE bookings ADD CONSTRAINT bookings_calendar_status_check
        CHECK (calendar_status IN ('none', 'added', 'failed', 'removed', 'off'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
