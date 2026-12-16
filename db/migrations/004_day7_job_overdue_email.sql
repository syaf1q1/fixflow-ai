-- Day 7: an open JMB job that passes its due time gets ONE overdue email (to the contractor company and to the
-- staff member who assigned it). This column records when it was sent, so it is never sent twice (FR-32).
-- New databases get this from init.sql. For an existing database, run once:
--   docker compose exec -T db psql -U fixflow -d fixflow < db/migrations/004_day7_job_overdue_email.sql

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS overdue_emailed_at TIMESTAMPTZ;
