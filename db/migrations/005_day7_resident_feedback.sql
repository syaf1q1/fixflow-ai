-- Day 7, FR-33: after staff close a ticket the resident answers "is it fixed?"; "not fixed" reopens it.
-- A job on a ticket closed before the work was done becomes 'cancelled', so a reopened ticket can get a new job.
-- For a database created before 16 Dec 2026. Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/005_day7_resident_feedback.sql | docker compose exec -T db psql -U fixflow -d fixflow
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS feedback VARCHAR(10);
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS feedback_at TIMESTAMPTZ;
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS feedback_asked_at TIMESTAMPTZ;
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS reopened_count INT NOT NULL DEFAULT 0;
ALTER TABLE complaints DROP CONSTRAINT IF EXISTS complaints_feedback_check;
ALTER TABLE complaints ADD CONSTRAINT complaints_feedback_check CHECK (feedback IN ('fixed', 'not_fixed'));

ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_status_check;
ALTER TABLE jobs ADD CONSTRAINT jobs_status_check
    CHECK (status IN ('assigned', 'accepted', 'in_progress', 'done', 'verified', 'cancelled'));
UPDATE jobs j SET status = CASE WHEN j.status = 'done' THEN 'verified' ELSE 'cancelled' END
FROM complaints c
WHERE c.id = j.complaint_id AND c.status IN ('closed', 'rejected') AND j.status NOT IN ('verified', 'cancelled');
