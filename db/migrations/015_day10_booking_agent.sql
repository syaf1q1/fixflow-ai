-- Day 10 (FR-48): bookings with guests, fee and deposit, payment receipts, deposit refunds, reminders, and the AI
-- booking assistant in Telegram (source = 'agent'). Facility fees, deposits, most guests and longest booking are on
-- facilities (migration 013).
-- For a database that already has migration 014. Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/015_day10_booking_agent.sql | docker compose exec -T db psql -U fixflow -d fixflow
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS guests INT CHECK (guests IS NULL OR guests > 0);
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS fee_rm NUMERIC(8, 2) NOT NULL DEFAULT 0;
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS deposit_rm NUMERIC(8, 2) NOT NULL DEFAULT 0;
-- free: nothing to pay; unpaid: waiting; receipt_sent: the resident sent a photo of the receipt; paid: staff checked it
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS payment VARCHAR(12) NOT NULL DEFAULT 'free'
    CHECK (payment IN ('free', 'unpaid', 'receipt_sent', 'paid'));
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS receipt_path VARCHAR(100);
-- none: no deposit; held: paid and kept until after use; refunded / kept (damage, not cleaned: with a note)
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS deposit_status VARCHAR(10) NOT NULL DEFAULT 'none'
    CHECK (deposit_status IN ('none', 'held', 'refunded', 'kept'));
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS reminded_at TIMESTAMPTZ;   -- the day-before Telegram reminder (once)
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS source VARCHAR(10) NOT NULL DEFAULT 'command'
    CHECK (source IN ('command', 'agent'));
