-- Improvement guide item 9 (FR-42): facility bookings. Residents ask through Telegram (/book); staff approve or
-- reject on the website; an exclusive facility (hall, BBQ pit) can be confirmed for only one booking per slot.
-- For a database created before 17 Dec 2026. Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/009_day8_facility_bookings.sql | docker compose exec -T db psql -U fixflow -d fixflow
CREATE TABLE IF NOT EXISTS facilities (
    id              SERIAL PRIMARY KEY,
    code            VARCHAR(20) NOT NULL UNIQUE,      -- what residents type: /book hall ...
    name            VARCHAR(80) NOT NULL,
    opens_at        TIME NOT NULL,
    closes_at       TIME NOT NULL CHECK (closes_at > opens_at),
    slot_minutes    INT NOT NULL CHECK (slot_minutes BETWEEN 30 AND 480),
    capacity        INT NOT NULL DEFAULT 1 CHECK (capacity BETWEEN 1 AND 200),  -- 1 = exclusive
    needs_approval  BOOLEAN NOT NULL DEFAULT true,    -- false: confirmed at once when there is room
    active          BOOLEAN NOT NULL DEFAULT true
);
CREATE TABLE IF NOT EXISTS facility_closures (
    id           SERIAL PRIMARY KEY,
    facility_id  INT NOT NULL REFERENCES facilities(id),
    starts_at    TIMESTAMPTZ NOT NULL,
    ends_at      TIMESTAMPTZ NOT NULL CHECK (ends_at > starts_at),
    reason       VARCHAR(120) NOT NULL,
    created_by   INT REFERENCES staff_users(id)
);
CREATE TABLE IF NOT EXISTS bookings (
    id           SERIAL PRIMARY KEY,
    facility_id  INT NOT NULL REFERENCES facilities(id),
    resident_id  INT NOT NULL REFERENCES residents(id),
    starts_at    TIMESTAMPTZ NOT NULL,
    ends_at      TIMESTAMPTZ NOT NULL CHECK (ends_at > starts_at),
    status       VARCHAR(12) NOT NULL CHECK (status IN ('requested', 'confirmed', 'rejected', 'cancelled')),
    note         VARCHAR(300),                        -- staff reason when rejected
    decided_by   INT REFERENCES staff_users(id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS bookings_slot_idx ON bookings (facility_id, starts_at);
-- Mock facilities for the demo condo (Malaysia time). Change them on the Bookings page.
INSERT INTO facilities (code, name, opens_at, closes_at, slot_minutes, capacity, needs_approval) VALUES
    ('hall', 'Multipurpose hall', '09:00', '23:00', 180, 1, true),
    ('bbq', 'BBQ area', '10:00', '23:00', 180, 1, true),
    ('badminton', 'Badminton court', '07:00', '22:00', 60, 1, false),
    ('meeting', 'Meeting room', '09:00', '21:00', 60, 1, false),
    ('pool', 'Swimming pool', '07:00', '21:00', 60, 20, false),
    ('gym', 'Gym', '06:00', '23:00', 60, 8, false)
ON CONFLICT (code) DO NOTHING;
