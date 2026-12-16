-- Improvement guide item 4 (FR-37): a responsible staff member per ticket, and escalation of overdue work.
-- For a database created before 17 Dec 2026. Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/006_day8_owner_escalation.sql | docker compose exec -T db psql -U fixflow -d fixflow
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS owner_id INT REFERENCES staff_users(id) ON DELETE SET NULL;
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS escalated_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS complaints_owner_idx ON complaints (owner_id);
-- Tickets that are ALREADY overdue count as escalated, so the first automatic check does not email the managers
-- about every old ticket at once. Only tickets that become overdue from now on are escalated by email.
UPDATE complaints SET escalated_at = now()
WHERE escalated_at IS NULL AND status NOT IN ('auto_replied', 'closed', 'rejected', 'linked')
  AND COALESCE(sla_due_at, created_at + make_interval(hours => CASE urgency WHEN 'emergency' THEN 1
      WHEN 'high' THEN 24 WHEN 'low' THEN 168 ELSE 72 END)) < now();
