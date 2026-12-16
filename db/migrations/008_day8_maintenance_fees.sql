-- Improvement guide items 5 and 7 (FR-40, FR-41): monthly maintenance-fee invoices, payments recorded by staff,
-- and reminder emails. For a database created before 17 Dec 2026. Safe to run again. Run once (PowerShell):
--   Get-Content db/migrations/008_day8_maintenance_fees.sql | docker compose exec -T db psql -U fixflow -d fixflow
ALTER TABLE units ADD COLUMN IF NOT EXISTS billing_email VARCHAR(255);  -- where fee reminders go (set by staff)

-- One row of settings (one property for now; Phase 2 makes this per property).
CREATE TABLE IF NOT EXISTS fee_settings (
    id                 INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    monthly_fee_rm     NUMERIC(10, 2) NOT NULL DEFAULT 250 CHECK (monthly_fee_rm > 0),
    reminder_day       INT NOT NULL DEFAULT 25 CHECK (reminder_day BETWEEN 1 AND 28),  -- "please pay" reminder
    cutoff_day         INT NOT NULL DEFAULT 28 CHECK (cutoff_day BETWEEN 1 AND 28),    -- payment cutoff
    followup_hour      INT NOT NULL DEFAULT 8 CHECK (followup_hour BETWEEN 0 AND 23)   -- day after cutoff, this hour
);
INSERT INTO fee_settings (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS fee_invoices (
    id          SERIAL PRIMARY KEY,
    unit_id     INT NOT NULL REFERENCES units(id),
    period      DATE NOT NULL CHECK (EXTRACT(DAY FROM period) = 1),  -- the month, as its first day
    amount_rm   NUMERIC(10, 2) NOT NULL CHECK (amount_rm > 0),
    issued_by   INT REFERENCES staff_users(id),
    issued_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (unit_id, period)
);
CREATE TABLE IF NOT EXISTS fee_payments (
    id           SERIAL PRIMARY KEY,
    invoice_id   INT NOT NULL REFERENCES fee_invoices(id),
    amount_rm    NUMERIC(10, 2) NOT NULL CHECK (amount_rm > 0),
    paid_on      DATE NOT NULL,
    method       VARCHAR(20) NOT NULL CHECK (method IN ('cash', 'transfer', 'cheque', 'card')),
    reference    VARCHAR(60),
    recorded_by  INT NOT NULL REFERENCES staff_users(id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS fee_payments_invoice_idx ON fee_payments (invoice_id);
-- One reminder of each kind per invoice. A failed email stays 'failed' and is tried again on the next run.
CREATE TABLE IF NOT EXISTS fee_reminders (
    id          SERIAL PRIMARY KEY,
    invoice_id  INT NOT NULL REFERENCES fee_invoices(id),
    kind        VARCHAR(10) NOT NULL CHECK (kind IN ('due_soon', 'overdue')),
    status      VARCHAR(10) NOT NULL CHECK (status IN ('sent', 'failed')),
    balance_rm  NUMERIC(10, 2) NOT NULL,
    sent_to     VARCHAR(255),
    attempts    INT NOT NULL DEFAULT 1,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (invoice_id, kind)
);
