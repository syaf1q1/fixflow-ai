-- Day 10 (FR-52): keep the resident's voice note or video with the ticket, so staff can play it.
-- The file is in uploads/ (random name, like photos); only the file name is stored. Safe to run again.
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS media_path VARCHAR(100);
